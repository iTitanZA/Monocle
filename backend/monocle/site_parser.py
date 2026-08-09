"""Site listing page parser: extracts game entries from HTML."""

from dataclasses import dataclass
from bs4 import BeautifulSoup


@dataclass
class ParsedEntry:
    title: str
    thumbnail_url: str
    source_url: str


def parse_fitgirl_listing(html: str) -> list[ParsedEntry]:
    """Parse a FitGirl listing page and return game entries.

    Extracts from each <article> element:
    - title: from <h1 class="entry-title"><a>...</a></h1> text
    - thumbnail_url: from <img> inside .entry-content or .post-thumbnail
    - source_url: from the <a> href in .entry-title

    Articles missing any of the three fields are skipped.
    Returns entries in DOM order.
    Returns empty list for empty/unparseable HTML.
    """
    if not html or not html.strip():
        return []

    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        return []

    articles = soup.find_all("article")
    entries: list[ParsedEntry] = []

    for article in articles:
        # Extract title and source_url from <h1 class="entry-title"><a href="...">Title</a></h1>
        title_element = article.find("h1", class_="entry-title")
        if not title_element:
            continue

        title_link = title_element.find("a")
        if not title_link:
            continue

        title = title_link.get_text(strip=True)
        if not title:
            continue

        source_url = title_link.get("href", "")
        if not source_url:
            continue

        # Extract thumbnail_url from <img> inside .entry-content or .post-thumbnail
        thumbnail_url = _extract_thumbnail(article)
        if not thumbnail_url:
            continue

        entries.append(ParsedEntry(
            title=title,
            thumbnail_url=thumbnail_url,
            source_url=source_url,
        ))

    return entries


def _extract_thumbnail(article) -> str:
    """Extract the first image URL from .entry-content or .post-thumbnail within an article.

    Returns the src attribute of the first <img> found, or empty string if none.
    """
    # Try .entry-content first
    content_div = article.find(class_="entry-content")
    if content_div:
        img = content_div.find("img")
        if img:
            src = img.get("src", "")
            if src:
                return src

    # Fall back to .post-thumbnail
    thumb_div = article.find(class_="post-thumbnail")
    if thumb_div:
        img = thumb_div.find("img")
        if img:
            src = img.get("src", "")
            if src:
                return src

    return ""


def parse_fitgirl_az_listing(html: str) -> list[ParsedEntry]:
    """Parse a FitGirl A-Z listing page and return game entries.

    The A-Z page contains a list of <li> elements, each with a single <a> link
    pointing to the game page. There are no thumbnails on this page.

    Entries that don't link to fitgirl-repacks.site game pages are skipped.
    Returns entries in DOM order.
    Returns empty list for empty/unparseable HTML.
    """
    if not html or not html.strip():
        return []

    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        return []

    # Find the main content area — the entry-content div inside the article
    content = soup.find("div", class_="entry-content")
    if not content:
        # Fallback: look for any <ul> or <ol> with game links
        content = soup

    entries: list[ParsedEntry] = []
    base_url = "https://fitgirl-repacks.site/"

    for li in content.find_all("li"):
        link = li.find("a")
        if not link:
            continue

        href = link.get("href", "")
        if not href:
            continue

        # Only include links to fitgirl-repacks.site game pages
        if not href.startswith(base_url):
            continue

        # Skip known non-game pages
        slug = href.replace(base_url, "").strip("/")
        if not slug or "/" in slug:
            # Skip date-based archive links (e.g., 2024/01/) and nested paths
            continue

        title = link.get_text(strip=True)
        if not title:
            continue

        entries.append(ParsedEntry(
            title=title,
            thumbnail_url="",  # A-Z page has no thumbnails
            source_url=href,
        ))

    return entries
