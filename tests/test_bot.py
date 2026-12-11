import asyncio
import random
import re
import unittest
from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from telethon.extensions import html
from telethon import TelegramClient, events, utils
from telethon.sessions import MemorySession
from telethon.tl.types import (
    Channel, User, Message, PeerChannel, PeerUser, UpdateNewChannelMessage,
    InputPeerChannel, InputUser, InputUserFromMessage, InputMessageEntityMentionName,
)

import botTaxi as bot


def make_event(**overrides):
    values = dict(
        chat_id=-1001234567890, sender_id=42, id=7,
        is_group=True, is_channel=True,
        raw_text='Toshkentdan Rishtonga 1 kishi bor',
        chat=Channel(id=1234567890, title='Taxi & yo‘lovchi', photo=None, date=None),
        sender=User(id=42, first_name='Ali', last_name='Valiyev', username='test_user'),
        message=SimpleNamespace(post_author=None),
        get_chat=AsyncMock(), get_sender=AsyncMock(),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class FilterTests(unittest.TestCase):
    def test_every_existing_keyword_still_matches(self):
        for keyword in bot.KEYWORDS:
            with self.subTest(keyword=keyword):
                self.assertTrue(bot.matches_keywords(keyword))
                self.assertTrue(bot.matches_keywords(keyword.upper()))

    def test_matches_original_on_random_corpus(self):
        old = re.compile('|'.join(re.escape(k) for k in bot.KEYWORDS), re.I)
        rng = random.Random(42)
        words = 'Salom bugun ertaga yo‘l tez Toshkent Rishton arzon yangi'.split()
        for _ in range(1500):
            text = ' '.join(rng.choices(words, k=rng.randint(1, 30)))
            if rng.random() < 0.5:
                text += ' ' + rng.choice(bot.KEYWORDS)
            self.assertEqual(bool(old.search(text)), bot.matches_keywords(text), text)

    def test_spaces_newlines_and_apostrophes(self):
        for text in ('1 kishi\nbor', 'ODAM    BOR', 'o‘zimizdan kim bor', 'одам\tбор',
                     '1 KİSHİ BOR', '1 kıshı bor', 'maſhina kerak'):
            self.assertTrue(bot.matches_keywords(text), text)
        for text in ('', 'Salom akalar', 'Bugun ob-havo yaxshi'):
            self.assertFalse(bot.matches_keywords(text))


class CacheTests(unittest.TestCase):
    def test_lru_evicts_one_entry_and_preserves_recent_entries(self):
        cache = bot.TTLCache(2)
        cache.put(1, 'one')
        cache.put(2, 'two')
        self.assertEqual(cache.get(1), 'one')
        cache.put(3, 'three')
        self.assertIsNone(cache.get(2))
        self.assertEqual(cache.get(1), 'one')

    def test_expiration_uses_monotonic_time(self):
        with patch.object(bot.time, 'monotonic', return_value=10):
            cache = bot.TTLCache(2, ttl=5)
            cache.put(1, 'one')
        with patch.object(bot.time, 'monotonic', return_value=16):
            self.assertIsNone(cache.get(1))


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = SimpleNamespace(send_message=AsyncMock())
        self.patches = [
            patch.object(bot, 'client', self.client),
            patch.object(bot, 'CHAT_CACHE', bot.TTLCache(10)),
            patch.object(bot, 'SENDER_CACHE', bot.TTLCache(10)),
            patch.object(bot, 'METADATA_REQUESTS', {}),
            patch.object(bot, 'TARGET_ENTITIES', {-10099: 'input_peer'}),
            patch.object(bot, 'DELIVERY_READY', None),
            patch.object(bot, 'FLOW_COUNTS', Counter()),
        ]
        for item in self.patches:
            item.start()

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()

    async def test_fast_path_never_fetches_metadata(self):
        event = make_event()
        await bot.handler(event)
        event.get_chat.assert_not_awaited()
        event.get_sender.assert_not_awaited()
        self.client.send_message.assert_awaited_once()
        self.assertEqual(self.client.send_message.call_args.args[0], 'input_peer')
        self.assertIn('Ali Valiyev</a>', self.client.send_message.call_args.args[1])
        self.assertNotIn('@test_user', self.client.send_message.call_args.args[1])

    async def test_unmatched_private_skipped_and_target_chats_do_no_io(self):
        for values in (
            {'raw_text': 'Salom'}, {'is_group': False, 'is_channel': False},
            {'chat_id': bot.TARGET_CHAT_IDS[0]},
        ):
            event = make_event(**values)
            await bot.handler(event)
            event.get_sender.assert_not_awaited()
        self.client.send_message.assert_not_awaited()

    async def test_cache_avoids_network_for_missing_entities(self):
        await bot.handler(make_event())
        event = make_event(chat=None, sender=None)
        await bot.handler(event)
        event.get_chat.assert_not_awaited()
        event.get_sender.assert_not_awaited()

    async def test_sparse_sender_does_not_erase_known_phone(self):
        sender = User(id=42, first_name='Ali', phone='998901234567', username='ali')
        await bot.get_sender_info(make_event(sender=sender))
        sparse = User(id=42, first_name='Ali', username='ali')
        event = make_event(sender=sparse)
        info = await bot.get_sender_info(event)
        self.assertEqual(info['phone'], '998901234567')
        event.get_sender.assert_not_awaited()
        plain, _ = html.parse(bot.format_announcement(
            'odam bor', event.chat_id, event.id, {'title': 'Guruh', 'username': None}, info,
        ))
        self.assertNotIn('Berkitilgan', plain)
        self.assertIn('+998901234567', plain)

    async def test_min_sender_merges_new_phone_and_retains_known_username(self):
        await bot.get_sender_info(make_event(sender=User(id=42, first_name='Ali', username='ali')))
        event = make_event(sender=User(id=42, first_name='Ali', phone='998901234567', min=True))
        info = await bot.get_sender_info(event)
        self.assertEqual(info['username'], 'ali')
        self.assertEqual(info['phone'], '998901234567')
        event.get_sender.assert_not_awaited()

    async def test_username_missing_uses_known_user_without_resolving_id_again(self):
        event = make_event(sender=User(id=42, access_hash=123456, first_name='Ali', phone='998901234567'))
        await bot.handler(event)
        call = self.client.send_message.call_args
        self.assertIsNone(call.kwargs['parse_mode'])
        mentions = [e for e in call.kwargs['formatting_entities'] if isinstance(e, InputMessageEntityMentionName)]
        self.assertEqual(len(mentions), 2)
        self.assertIsInstance(mentions[0].user_id, InputUser)
        self.assertEqual(mentions[0].user_id.user_id, 42)
        self.assertEqual(mentions[0].user_id.access_hash, 123456)
        self.assertIn('+998901234567', call.args[1])
        event.get_sender.assert_not_awaited()

    async def test_id_only_profile_uses_source_message_when_no_access_hash(self):
        event = make_event(
            sender=User(id=42, first_name='Ali'),
            input_chat=InputPeerChannel(1234567890, 123456),
        )
        await bot.handler(event)
        entities = self.client.send_message.call_args.kwargs['formatting_entities']
        mention = next(e for e in entities if isinstance(e, InputMessageEntityMentionName))
        self.assertIsInstance(mention.user_id, InputUserFromMessage)
        self.assertEqual(mention.user_id.user_id, 42)
        self.assertEqual(mention.user_id.msg_id, event.id)
        event.get_sender.assert_not_awaited()

    async def test_metadata_timeout_still_delivers_with_profile(self):
        async def slow():
            await asyncio.sleep(1)
        event = make_event(chat=None, sender=None,
                           get_chat=AsyncMock(side_effect=slow), get_sender=AsyncMock(side_effect=slow))
        with patch.object(bot, 'METADATA_TIMEOUT', 0.01):
            await bot.handler(event)
        self.client.send_message.assert_awaited_once()
        self.assertIn('tg://user?id=42', self.client.send_message.call_args.args[1])
        self.assertFalse(bot.METADATA_REQUESTS)

    async def test_concurrent_metadata_requests_are_coalesced(self):
        async def fetch():
            await asyncio.sleep(0.01)
            return User(id=42, username='test_user')
        event = make_event(sender=None, get_sender=AsyncMock(side_effect=fetch))
        results = await asyncio.gather(*(bot.get_sender_info(event) for _ in range(20)))
        event.get_sender.assert_awaited_once()
        self.assertTrue(all(result['username'] == 'test_user' for result in results))

    async def test_one_failed_target_does_not_block_another(self):
        self.client.send_message.side_effect = [RuntimeError('Forbidden'), None]
        with patch.object(bot, 'TARGET_ENTITIES', {1: 'one', 2: 'two'}):
            with self.assertLogs(bot.logger, level='ERROR'):
                await bot.handler(make_event())
        self.assertEqual(self.client.send_message.await_count, 2)
        self.assertEqual(bot.FLOW_COUNTS['sent'], 1)
        self.assertEqual(bot.FLOW_COUNTS['errors'], 1)

    async def test_startup_message_waits_until_targets_are_ready(self):
        ready = asyncio.Event()
        with patch.object(bot, 'DELIVERY_READY', ready):
            task = asyncio.create_task(bot.handler(make_event()))
            await asyncio.sleep(0)
            self.client.send_message.assert_not_awaited()
            ready.set()
            await task
        self.client.send_message.assert_awaited_once()

    async def test_real_telethon_dispatch_handles_incoming_and_own_group_messages(self):
        # Haqiqiy EventBuilder/dispatch, tarmoqqa ulanmaydi va sessiya faylini ochmaydi.
        real = TelegramClient(MemorySession(), 12345, '0' * 32)
        real._mb_entity_cache.set_self_user(100, False, 0)
        real.send_message = AsyncMock()
        real.add_event_handler(bot.observe_update, events.Raw())
        real.add_event_handler(bot.handler, events.NewMessage())
        channel = make_event().chat
        channel.megagroup = True
        sender = make_event().sender
        with patch.object(bot, 'client', real):
            for outgoing in (False, True):
                message = Message(
                    id=7, peer_id=PeerChannel(channel.id),
                    date=datetime.now(timezone.utc), message='Toshkentdan Rishtonga 1 kishi bor',
                    from_id=PeerUser(sender.id), out=outgoing,
                )
                update = UpdateNewChannelMessage(message, pts=1, pts_count=1)
                # Serverdagi aynan shu warning oddiy preprocessing vaqtida chiqadi.
                with self.assertWarnsRegex(UserWarning, 'Using async sessions support'):
                    prepared = await utils.maybe_async(real._preprocess_updates([update], [sender], [channel]))
                self.assertEqual(prepared, [update])
                await real._dispatch_update(update)
        self.assertEqual(real.send_message.await_count, 2)
        self.assertEqual(bot.FLOW_COUNTS['updates'], 2)
        self.assertEqual(bot.FLOW_COUNTS['messages'], 2)
        self.assertEqual(bot.FLOW_COUNTS['matched'], 2)
        self.assertEqual(bot.FLOW_COUNTS['sent'], 2)


class RefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_group_is_discovered_on_the_next_refresh(self):
        first = make_event().chat
        second = Channel(id=111222333, title='Yangi guruh', photo=None, date=None, megagroup=True)
        scans = [[SimpleNamespace(id=-1001234567890, entity=first)], [
            SimpleNamespace(id=-1001234567890, entity=first),
            SimpleNamespace(id=-100111222333, entity=second),
        ]]

        async def dialogs(**kwargs):
            self.assertTrue(kwargs['ignore_migrated'])
            for dialog in scans.pop(0):
                yield dialog

        with patch.object(bot, 'client', SimpleNamespace(iter_dialogs=dialogs)), \
                patch.object(bot, 'CHAT_CACHE', bot.TTLCache(10)), \
                patch.object(bot, 'MONITORED_CHAT_IDS', set()):
            self.assertEqual(await bot.warm_up_cache(), 1)
            self.assertEqual(await bot.warm_up_cache(), 2)
            self.assertIn(-100111222333, bot.MONITORED_CHAT_IDS)
            self.assertEqual(bot.CHAT_CACHE.get(-100111222333)['title'], 'Yangi guruh')

    async def test_refresh_repeats_every_60_seconds_and_requests_updates(self):
        warm = AsyncMock(side_effect=[1, 2])
        sync = AsyncMock()
        sleep = AsyncMock(side_effect=[None, None, asyncio.CancelledError()])
        with patch.object(bot.asyncio, 'sleep', sleep), \
                patch.object(bot, 'warm_up_cache', warm), \
                patch.object(bot, 'request_update_sync', sync), \
                patch.object(bot, 'log_flow_status') as status:
            with self.assertRaises(asyncio.CancelledError):
                await bot.cache_refresher()
        self.assertEqual(warm.await_count, 2)
        self.assertEqual(sync.await_count, 2)
        self.assertEqual(status.call_count, 2)
        self.assertTrue(all(call.args == (60,) for call in sleep.call_args_list))

    async def test_failed_refresh_still_syncs_updates_and_reports_flow(self):
        with patch.object(bot.asyncio, 'sleep', AsyncMock(side_effect=[None, asyncio.CancelledError()])), \
                patch.object(bot, 'warm_up_cache', AsyncMock(side_effect=RuntimeError('Network error'))), \
                patch.object(bot, 'request_update_sync', AsyncMock()) as sync, \
                patch.object(bot, 'log_flow_status') as status:
            with self.assertLogs(bot.logger, level='ERROR'), self.assertRaises(asyncio.CancelledError):
                await bot.cache_refresher()
        sync.assert_awaited_once()
        status.assert_called_once()


class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def check_startup(self, *, needs_dialogs=False, cache_failure=False):
        fake = SimpleNamespace(
            start=AsyncMock(), disconnect=AsyncMock(),
            get_input_entity=AsyncMock(return_value='ready_peer'),
            add_event_handler=Mock(), run_until_disconnected=AsyncMock(),
            catch_up=AsyncMock(),
        )
        if needs_dialogs:
            fake.get_input_entity.side_effect = [ValueError('Missing entity')] + ['ready_peer'] * len(set(bot.TARGET_CHAT_IDS))

        async def started():
            self.assertEqual(fake.add_event_handler.call_count, 2)

        fake.start.side_effect = started
        warm = AsyncMock(return_value=3)
        if cache_failure:
            warm.side_effect = RuntimeError('Dialog scan failed')
        with patch.object(bot, 'client', None), \
                patch.object(bot, 'TelegramClient', return_value=fake), \
                patch.object(bot, 'TARGET_ENTITIES', {}), \
                patch.object(bot, 'METADATA_REQUESTS', {}), \
                patch.object(bot, 'warm_up_cache', warm):
            await bot.main()
            self.assertEqual(bot.TARGET_ENTITIES[bot.TARGET_CHAT_IDS[0]], 'ready_peer')
        warm.assert_awaited_once()
        self.assertEqual(fake.add_event_handler.call_count, 2)
        listener = fake.add_event_handler.call_args_list[1].args[1]
        self.assertIsNone(listener.incoming)
        self.assertIsNone(listener.outgoing)
        fake.catch_up.assert_awaited_once()
        fake.run_until_disconnected.assert_awaited_once()
        fake.disconnect.assert_awaited_once()
        self.assertEqual(fake.get_input_entity.await_count, len(set(bot.TARGET_CHAT_IDS)) + int(needs_dialogs))

    async def test_cached_target_starts_and_disconnects_cleanly(self):
        await self.check_startup()

    async def test_new_session_resolves_target_after_loading_dialogs(self):
        await self.check_startup(needs_dialogs=True)

    async def test_dialog_scan_failure_does_not_stop_ready_bot(self):
        with self.assertLogs(bot.logger, level='ERROR'):
            await self.check_startup(cache_failure=True)


