"""Pattern registry: ``classify`` returns the first pattern whose ``match`` accepts a URL. Order:
host-specific, then extension and content, then gitbook, then ``docs_probe`` last."""

from __future__ import annotations

from pagespring.base import Pattern
from pagespring.patterns.adobe_helpx import AdobeHelpxPattern
from pagespring.patterns.api_spec import ApiSpecPattern
from pagespring.patterns.apple_help import AppleHelpPattern
from pagespring.patterns.archive_download import ArchiveDownloadPattern
from pagespring.patterns.chapter_crawl import ChapterCrawlPattern
from pagespring.patterns.docs_probe import DocsProbePattern
from pagespring.patterns.gitbook import GitBookPattern
from pagespring.patterns.github_markdown import GitHubMarkdownPattern
from pagespring.patterns.llms_txt import LlmsTxtPattern
from pagespring.patterns.microsoft_support import MicrosoftSupportPattern
from pagespring.patterns.openstax import OpenStaxPattern
from pagespring.patterns.pdf_url import PdfUrlPattern
from pagespring.patterns.readthedocs import ReadTheDocsPattern
from pagespring.patterns.salesforce_knowledge import SalesforceKnowledgePattern
from pagespring.patterns.single_page import SinglePagePattern
from pagespring.patterns.sitemap_crawl import SitemapCrawlPattern
from pagespring.patterns.zendesk_help import ZendeskHelpPattern

PATTERNS: list[Pattern] = [
    AppleHelpPattern(),
    LlmsTxtPattern(),
    ReadTheDocsPattern(),
    GitHubMarkdownPattern(),
    ZendeskHelpPattern(),
    SalesforceKnowledgePattern(),
    MicrosoftSupportPattern(),
    AdobeHelpxPattern(),
    OpenStaxPattern(),
    ApiSpecPattern(),
    PdfUrlPattern(),
    ArchiveDownloadPattern(),
    SitemapCrawlPattern(),
    ChapterCrawlPattern(),
    SinglePagePattern(),
    GitBookPattern(),
    DocsProbePattern(),
]


# The ``ingest`` option that asks for each opt-in pattern.
OPT_IN_OPTIONS = {"chapter_crawl": "--chapters", "single_page": "--page"}


def classify(url: str) -> Pattern | None:
    """Return the first pattern that matches ``url``, or None."""
    for pattern in PATTERNS:
        if pattern.match(url):
            return pattern
    return None


def pattern_by_name(name: str) -> Pattern | None:
    """Return the registered pattern named ``name``, or None (renamed/removed)."""
    for pattern in PATTERNS:
        if pattern.name == name:
            return pattern
    return None
