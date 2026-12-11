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

    def test_requested_layout_quote_and_contact_spacing(self):
        text = 'Toshkentdan Rishtonga\n2 kishi bor. Hozirga mashina kerak.'
        plain, entities = html.parse(self.format(text))
        self.assertTrue(plain.startswith('🚕 YANGI • ZAKAZ\n\n'))
        self.assertIn('│ 👤 Ali <Valiyev> 🚕\n│\n│ 📞 +998901234567\n│\n│ 📍 Xabarga o‘tish', plain)
        quotes = [e for e in entities if type(e).__name__ == 'MessageEntityBlockquote']
        self.assertEqual(len(quotes), 1)
        quote = quotes[0]
        encoded = plain.encode('utf-16-le')
        self.assertEqual(encoded[quote.offset * 2:(quote.offset + quote.length) * 2].decode('utf-16-le'), text)
        self.assertNotIn('Ishonch:', plain)
        self.assertNotIn('User ID', plain)
        self.assertNotIn('Guruh:', plain)
        self.assertNotIn('@ali', plain)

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

    def test_basic_group_does_not_produce_invalid_message_link(self):
        formatted = self.format(chat_id=-123)
        self.assertNotIn('Xabarga o‘tish', self.links(formatted))
        self.assertIn('Xabarga havola mavjud emas', formatted)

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
        self.assertTrue(any(type(e).__name__ == 'MessageEntityBlockquote' for e in entities))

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
        self.assertNotIn('Profilga o‘tish', self.links(formatted))
        self.assertIn('Xabarga o‘tish', self.links(formatted))
