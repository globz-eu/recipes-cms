from bs4 import BeautifulSoup

INTERNAL_LINK_TYPES = ["page", "document"]


def unlink_internal_links(html: str) -> str:
    """The rich text with page and document links replaced by their link text."""
    soup = BeautifulSoup(html, "html.parser")
    links = soup.find_all("a", attrs={"linktype": INTERNAL_LINK_TYPES})
    if not links:
        return html
    for link in links:
        link.unwrap()
    return str(soup)
