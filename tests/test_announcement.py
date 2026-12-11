import unittest

from telethon.extensions import html

import botTaxi as bot


class AnnouncementTests(unittest.TestCase):
    def format(self, text='Toshkentdan Rishtonga 2 kishi bor', *, username='ali',
               chat_id=-1001234567890, chat_username=None, phone='998901234567'):
        return bot.format_announcement(
            text, chat_id, 73, {'title': 'Taxi guruhi', 'username': chat_username},
            {'id': 42, 'is_user': True, 'display_name': 'Ali <Valiyev> 🚕',
             'username': username, 'phone': phone},
        )

    def links(self, formatted):
        plain, entities = html.parse(formatted)
        encoded = plain.encode('utf-16-le')
        return {
            encoded[e.offset * 2:(e.offset + e.length) * 2].decode('utf-16-le'): e.url
            for e in entities if getattr(e, 'url', None)
        }

    def test_requested_layout_bold_text_and_contact_spacing(self):
        text = 'Toshkentdan Rishtonga\n2 kishi bor. Hozirga mashina kerak.'
        plain, entities = html.parse(self.format(text))
        self.assertTrue(plain.startswith('🚕 YANGI • ZAKAZ\n\n'))
        self.assertIn('│ 👤 Ali <Valiyev> 🚕\n│\n│ 📞 +998901234567\n│\n│ 📍 Xabarga o‘tish', plain)
        encoded = plain.encode('utf-16-le')
        bold_texts = [
            encoded[e.offset * 2:(e.offset + e.length) * 2].decode('utf-16-le')
            for e in entities if type(e).__name__ == 'MessageEntityBold'
        ]
        self.assertIn(text, bold_texts)
        self.assertFalse(any(type(e).__name__ == 'MessageEntityBlockquote' for e in entities))
        self.assertNotIn('Ishonch:', plain)
        self.assertNotIn('User ID', plain)
        self.assertNotIn('Guruh:', plain)
        self.assertNotIn('@ali', plain)
        self.assertIn('📝 Matn:\n' + text, plain)

    def test_nickname_and_footer_use_username_for_same_profile(self):
        links = self.links(self.format())
        self.assertEqual(links['Ali <Valiyev> 🚕'], 'https://t.me/ali')
        self.assertEqual(links['Profilga o‘tish'], 'https://t.me/ali')

    def test_nickname_and_footer_use_id_without_username(self):
        links = self.links(self.format(username=None))
        self.assertEqual(links['Ali <Valiyev> 🚕'], 'tg://user?id=42')
        self.assertEqual(links['Profilga o‘tish'], 'tg://user?id=42')

    def test_private_source_link_points_to_exact_original_message(self):
        self.assertEqual(self.links(self.format())['Xabarga o‘tish'], 'https://t.me/c/1234567890/73')

    def test_public_source_link_points_to_exact_original_message(self):
        self.assertEqual(self.links(self.format(chat_username='source_taxi'))['Xabarga o‘tish'],
                         'https://t.me/source_taxi/73')

    def test_basic_group_uses_android_group_and_message_id_link(self):
        formatted = self.format(chat_id=-123)
        self.assertEqual(self.links(formatted)['Xabarga o‘tish'], 'tg://openmessage?chat_id=123&message_id=73')
        self.assertNotIn('Xabarga havola mavjud emas', formatted)

    def test_basic_group_id_starting_with_100_is_not_mistaken_for_supergroup(self):
        self.assertEqual(self.links(self.format(chat_id=-100123456))['Xabarga o‘tish'],
                         'tg://openmessage?chat_id=100123456&message_id=73')

    def test_invalid_ids_do_not_create_broken_message_links(self):
        self.assertIsNone(bot.build_message_link(None, None, 73))
        self.assertIsNone(bot.build_message_link(-1001234567890, None, 0))

    def test_phone_is_plain_and_retained_from_text_with_passenger_count(self):
        formatted = self.format('91 151 34 16 2 kishi bor', phone=None)
        plain, entities = html.parse(formatted)
        self.assertIn('📞 +998911513416', plain)
        self.assertNotIn('Berkitilgan', plain)
        self.assertFalse(any(type(e).__name__ == 'MessageEntityCode' for e in entities))

    def test_available_international_profile_phone_is_retained(self):
        self.assertIn('+77011234567', self.format(phone='77011234567'))

    def test_missing_phone_is_not_invented(self):
        self.assertIn('📞 Berkitilgan', self.format(phone=None))

    def test_html_and_emoji_are_preserved_without_becoming_markup(self):
        text = '🚕 <b>odam bor</b> & 2 < 3'
        plain, entities = html.parse(self.format(text))
        self.assertIn(text, plain)
        self.assertIn('Ali <Valiyev> 🚕', plain)
        self.assertFalse(any(type(e).__name__ == 'MessageEntityBlockquote' for e in entities))
        encoded = plain.encode('utf-16-le')
        self.assertTrue(any(
            type(e).__name__ == 'MessageEntityBold'
            and encoded[e.offset * 2:(e.offset + e.length) * 2].decode('utf-16-le') == text
            for e in entities
        ))

    def test_long_emoji_message_fits_and_keeps_contact_and_origin_links(self):
        formatted = self.format('🚕' * 4096 + '\n91 151 34 16', phone=None)
        plain, _ = html.parse(formatted)
        self.assertLess(len(plain.encode('utf-16-le')) // 2, 4096)
        self.assertIn('…', plain)
        self.assertIn('+998911513416', plain)
        links = self.links(formatted)
        self.assertIn('Xabarga o‘tish', links)
        self.assertIn('Profilga o‘tish', links)

    def test_anonymous_channel_does_not_invent_private_user_profile(self):
        formatted = bot.format_announcement(
            'odam bor', -1001234567890, 73, {'title': 'Taxi', 'username': None}, None, 'Ali <admin>',
        )
        plain, _ = html.parse(formatted)
        self.assertIn('Ali <admin>', plain)
        self.assertIn('Ali <admin> (guruh nomidan)', plain)
        self.assertNotIn('Profilga o‘tish', self.links(formatted))
        self.assertIn('Xabarga o‘tish', self.links(formatted))

    def test_known_group_sender_is_marked_and_group_link_is_preserved(self):
        formatted = bot.format_announcement(
            'odam bor', -1001234567890, 73, {'title': 'Taxi', 'username': None},
            {'id': -1001234567890, 'is_user': False, 'display_name': 'Taxi <guruh>',
             'username': 'taxi_group', 'phone': None},
        )
        plain, _ = html.parse(formatted)
        self.assertIn('Taxi <guruh> (guruh nomidan)', plain)
        self.assertEqual(self.links(formatted)['Taxi <guruh>'], 'https://t.me/taxi_group')

    def test_anonymous_without_signature_uses_group_name_and_marker(self):
        formatted = bot.format_announcement(
            'odam bor', -1001234567890, 73, {'title': 'Sinov guruhi', 'username': None}, None,
        )
        plain, _ = html.parse(formatted)
        self.assertIn('Sinov guruhi (guruh nomidan)', plain)
        self.assertNotIn('Profilga o‘tish', self.links(formatted))

    def test_user_sender_is_not_marked_as_group_sender(self):
        plain, _ = html.parse(self.format())
        self.assertNotIn('(guruh nomidan)', plain)
