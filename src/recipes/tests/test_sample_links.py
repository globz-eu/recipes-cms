from django.test import SimpleTestCase

from recipes.sample_links import unlink_internal_links


class UnlinkInternalLinksTests(SimpleTestCase):
    def test_page_link_becomes_its_text(self):
        html = '<p>See <a id="3" linktype="page">the pasta</a> now.</p>'

        self.assertEqual(unlink_internal_links(html), "<p>See the pasta now.</p>")

    def test_document_link_becomes_its_text(self):
        html = '<p><a id="7" linktype="document">the <b>PDF</b></a></p>'

        self.assertEqual(unlink_internal_links(html), "<p>the <b>PDF</b></p>")

    def test_external_link_is_kept(self):
        html = '<p><a href="https://example.com/a?b=1&amp;c=2">site</a></p>'

        self.assertEqual(unlink_internal_links(html), html)

    def test_only_internal_links_are_unwrapped(self):
        html = '<a linktype="page" id="1">in</a> <a href="https://x.org">out</a>'

        self.assertEqual(
            unlink_internal_links(html), 'in <a href="https://x.org">out</a>'
        )

    def test_text_without_links_is_unchanged(self):
        self.assertEqual(unlink_internal_links("<p>Mix.</p>"), "<p>Mix.</p>")
        self.assertEqual(unlink_internal_links(""), "")

    def test_html_without_internal_links_is_not_reserialised(self):
        html = "<p>Mix<br>well &amp; <b>fast</b></p><p>"

        self.assertEqual(unlink_internal_links(html), html)
