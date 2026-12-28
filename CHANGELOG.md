# Changelog

All notable changes to **pagespring** are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/); the project aims to follow
semantic versioning.

## [0.30.0] — 2026-12-27

### Added

- **`refresh` says what changed.** A `changed` line counts the pages new, gone, edited and the same, PDFs
  included, and `pagespring changes <slug>` lists them: each edited page with how many words were added and
  removed and the first place that differs, largest edit first.
- **`incoming/<slug>/changes.json`** holds that record, written when a `refresh` or a same-source `ingest`
  replaces a manual with different content.
- **`pagespring freeze <slug>... --reason <why>`** marks manuals `refresh` must leave alone, such as one whose
  source is gone, so a sweep can exit `0`. `refresh` prints them as `skipped` with the date and reason, `status`
  shows `frozen`, and `pagespring unfreeze <slug>...` removes the mark.
- **The manifest schema is 11**, for the new `frozen` key.

### Changed

- **A `changed` line of `refresh` is longer**: the counts follow `<slug>: changed`.
- **`localize` keeps an OpenStax book's held pictures across OpenStax releases.** Every picture address changes at
  a release; the picture's id in it does not, so a held picture is reused by its id without asking the server,
  whether or not `images.json` records it.

## [0.29.0] — 2026-12-25

### Changed

- **`localize` keeps a picture whose address names it by the MD5 of its bytes**, as `help.apple.com` does,
  without asking the server. When Apple republishes such a guide at new addresses, the pictures already held
  are reused under the names they have, not downloaded again.
- **`localize` no longer asks about a held picture at one of Apple's id addresses**, as in the iPhone, iPad and
  Mac guides. Apple gives a changed picture a new address. `docs/usage.md` says how to fetch a manual's
  pictures again on purpose.
- **`localize` re-points the pictures a manual already holds in one rewrite of the file**, which takes minutes
  off a manual with thousands of them.
- **Apple guides are read faster** in `ingest`, `refresh` and `renormalize`, with the same result.
- **Requires pw-core 1.4** (`pw-core[cli]~=1.4.0`), and with it pw-foundation 1.3, which logs a warning when a
  number setting such as `COLLAPSE_KEEP_PCT` cannot be read. The default is used, as before.

## [0.28.0] — 2026-12-23

### Added

- **`pagespring ingest --page <url>`** stages one web page as the whole manual. `refresh` keeps reading it
  that way.
- **`pagespring ingest --title <name>`** names the manual in place of the title its source gives. `refresh`
  and `renormalize` keep it; an `ingest` without it puts the source's title back. The manifest records the
  choice as `title_given` (schema 10).

### Changed

- **`ingest --chapters` can read chapters an opening page links by query**, such as
  `/manual?page=setup` and `/manual?page=mixing`, where that page links no other page in its folder. A
  `?page=` link holding a space, a control character or a letter outside ASCII can stop the ingest with a
  message naming the link.
- **The Hugo route can leave out the site's own search page**, such as one built on Tipue Search. A staged
  manual loses it at its next ingest or `refresh`.
- **`patterns` marks an opt-in pattern** with the `ingest` option that asks for it.

### Fixed

- **A page carrying a per-visit form token** (a hidden field in its content) no longer reads as changed at
  every `refresh`: hidden fields are left out of a `sitemap.xml` crawl, a Starlight site and what `ingest
  --chapters` and `--page` stage.
- **`ingest --chapters` stages the opening page once** when a chapter link serves the same `<body>` at
  another address.
- **A message that says to re-ingest a manual** can name options it needs, such as `--chapters`.

## [0.27.0] — 2026-12-22

### Changed

- **The Hugo route strips one more theme's page chrome**: a product-version stamp, an in-page contents box,
  language links and a search-results block. A staged manual loses them at its next ingest or `refresh`.
- **Requires pw-core 1.3** (`pw-core[cli]~=1.3.0`), and with it pw-foundation 1.2.

### Fixed

- **A page whose text hangs under list items with no list around them** is read, in a `sitemap.xml` crawl and
  under `ingest --chapters`. It was counted as lost, and a manual made of such pages was refused. The read is a
  heuristic: it can miss such a page, bring other text with it or leave some of the page's own out.
  `renormalize` applies it to a `raw/` kept by 0.25.0 or later.

## [0.26.0] — 2026-12-19

### Added

- **`pagespring ingest --chapters <url>`** reads a hand-built manual from its opening page: the page and
  the pages it links under its own folder, one hop. A heuristic looks for a contents list the chapters
  repeat and leaves it out of them. `refresh` keeps reading the manual that way.

### Changed

- **`github_markdown` drops standalone `<script>` and `<style>` blocks from `.md` pages**, and leaves the
  ones it is unsure of. `renormalize` applies it to a kept `raw/`.
- **Requires `markdown-it-py`** (`>=4.2,<5`), already installed through rich.
- **Requires pw-core 1.2** (`pw-core[cli]~=1.2.0`), and with it pw-foundation 1.1: a console traceback leaves out
  each frame's local variables, which `LOG_TRACEBACK_LOCALS=1` shows.

### Fixed

- **A Paligo box label whose last letter carries a combining mark** (a Hindi vowel sign, a Thai tone mark, a
  separate accent) gains its colon.
- **A page of a `sitemap.xml` crawl with no `<main>` or `<article>`** can keep text that was left out: only its
  largest block was staged. Other text on the page can come with it. `renormalize` applies it to a `raw/` kept
  by 0.25.0.
- **An accordion marked up as a tab list** keeps its panels.

## [0.25.0] — 2026-12-06

### Added

- **`PAGESPRING_MAX_PAGES`** lowers a crawl's page cap, for a trial ingest; a crawl the cap cuts
  short is marked `truncated`.
- **`PAGESPRING_CRAWL_DELAY_S`** sets the pause between crawl requests (default 0.25 s).
- **A long crawl logs `crawl.progress`** at most once every 30 seconds: pages staged and lost, seconds
  elapsed.
- **`pagespring compact-raw <slug>... | --all`** gzips the plain page text in kept `raw/` directories
  in place; the deliverable and manifest are untouched.

### Changed

- **Requires pw-core 1.1** (`pw-core[cli]~=1.1.0`). Its image matcher skips some refs 1.0 took, such as an
  `<img>` tag with a long run of attributes before `src=`. `localize` can leave such a ref remote, and `audit`
  can count it as `image_ref_declined`.
- **A `sitemap.xml` crawl, a Starlight crawl and an OpenStax crawl keep each page as fetched** in `raw/`, listed in
  `raw/fetched.json`, so `renormalize` re-extracts them; a raw kept by an earlier version re-joins its
  fragments as before. `renormalize` exits 2 on a kept `raw/fetched.json` it refuses.
- **Kept `raw/` page text is gzipped** (`.html.gz`, `.md.gz`, `.mdx.gz`); a raw kept plain by an earlier
  version still renormalizes.
- **Manifest schema 9**: `route`, the strategy or hand-off `docs_probe` took, and `normalized_by`,
  the version whose `normalize` last ran over the slug (set at ingest and by `renormalize`). `status`
  shows a route as `docs_probe/<route>`.
- **`broken_image_ref`'s advice** no longer suggests a re-ingest restores a file the source lacks.

### Fixed

- **OpenStax iframes are staged empty**: the comment inside an embed's iframe was staged as text. A book
  staged by an earlier version gains this at its next ingest, not by `renormalize`.
- **A Paligo box label gains a colon** only when its text ends in a letter, digit or closing bracket
  and holds no ASCII or full-width colon; a title with no text leaves only its anchors.
- **A Paligo box label keeps its heading's `lang` and `dir`**, and an empty `id` inside the title
  no longer becomes an anchor. Both Paligo fixes reach a manual staged by an earlier version at its next
  ingest, not by `renormalize`.
- **`audit` reads an opening tag's name as ended** where an HTML parser ends it (`repeated_edge_block`'s
  code) and where CommonMark ends a script or style block's name (`unrendered_text`).
- **A Salesforce page whose Aura bootstrap does not hold a JSON object** exits 2 with a message, not
  a traceback.
- **A NUL byte in a markdown page** no longer lets the code-span hiding swap in a span's text.
- **The quick-start URL routes**: README and usage.md ingest mdBook's own documentation.

## [0.24.0] — 2026-12-05

### Added

- **`audit` reports `unrendered_text`**: an html deliverable holding a `<script>` or `<style>`
  element or text inside an `<iframe>`, or a markdown one holding a `<script>` or `<style>` block
  on a page taken from a markdown file.
- **`audit` reports `repeated_edge_block`**: the same short block among the first or last few short
  blocks of most of a deliverable's pages, such as page chrome the pattern left in.

### Removed

- **A tag's publish run no longer creates a GitHub release**: it ends with the PyPI upload.

## [0.23.0] — 2026-11-29

### Fixed

- **Paligo box titles are labels, not headings**: the `class="title"` heading directly inside a note,
  tip, caution, warning or important box becomes a bold label of its text, `Note:`, so it no longer
  outranks the subheadings of the section the box sits in. An id on the heading or inside it is kept
  as a link target.
- **A lone Paligo picture is no longer wrapped in a table**: a `table.image-viewport` holding one
  picture and no text gives way to its content. A viewport holding more than one picture or any text
  is kept.
- **`zendesk_help` applies both Paligo fixes** to article bodies. They act only on a box's
  `class="title"` heading and a `table.image-viewport`.

### Changed

- **A tag's publish run creates its GitHub release**, titled with the tag and carrying generated
  notes, once the PyPI upload succeeds. Its artifact steps run on Node 24.

## [0.22.0] — 2026-11-23

### Fixed

- **A backslash-escaped backtick opens no inline code span**: the markdown patterns rewrite a link
  or image that follows one, and `audit` counts its image ref.
- **`localize` counts `remaining` and `gone` outside code samples**, as `audit` does: a sample's
  remote ref that never fetches no longer asks for another run. Sample refs are still fetched and
  re-pointed.

## [0.21.0] — 2026-11-21

### Changed

- **OpenStax deliverables carry an `<h1>` per chapter and per back-matter node**: each appendix, the
  answer key, references and the index get one, titled from the book tree the reader pages embed,
  which `--keep-raw` keeps as `raw/book-tree.json`. A preface that opens the book stays under the
  book title, and page headings keep their levels. A tree that disagrees with the crawled pages
  leaves the deliverable as before and logs `openstax.tree_mismatch`.
- **`renormalize` keeps the images a kept raw refs itself**: when a re-staged deliverable names
  `images/` files the pattern did not bundle, those files stay, orphans are pruned as `localize`
  prunes them, and the manifest records the count and `localized_sha256`. Any other changed replay
  still clears `images/`.

### Fixed

- **An image pass stopped by Ctrl-C or an error before it re-points anything keeps the recorded
  `localized_sha256`** (`localize`, `ingest --download-images`) of a deliverable with bundled
  images, so later damage to it still reads as damaged, not unverifiable.

## [0.20.0] — 2026-11-07

### Fixed

- **`audit` skips image refs inside code samples**: `broken_image_ref`, `localize_incomplete`,
  `image_ref_declined` and `image_source_gone` no longer count a ref inside a markdown deliverable's
  fenced or indented code block or inline code span, or markdown image syntax inside a `<pre>` or
  `<code>` element in either kind. A real `<img>` tag inside those elements still counts.

## [0.19.0] — 2026-11-03

### Added

- **A vendor domain that redirects into its Zendesk Help Center ingests that center**: when the
  probe's fetch lands on a `/hc/` path, `docs_probe` hands that URL to `zendesk_help`, and the slug
  names the seed's host (plus the article, when the redirect lands on one).
- **`audit` reports `image_source_gone`** for remote image refs whose source answered `404` or `410`
  on the last image pass and that have no cached copy; they no longer count toward
  `localize_incomplete`. `images.json` lists them under `gone`.
- **`audit` reports `image_ref_declined`** for remote image refs `localize` does not fetch (not an
  image URL, an unreadable host or port, an uppercase markdown scheme); they no longer count toward
  `localize_incomplete`.
- **A release tag must be on `main`'s tip**: `bin/check-release` refuses any other commit, publish
  runs it first against `origin/main`, and `bin/setup` installs a pre-push hook that refuses a tag
  off the main the remote will hold (asking the remote for it) and says what to do instead.

### Changed

- **`localize` counts gone images apart**: it prints how many remaining refs a re-run can still
  fetch and how many are gone at the source, instead of advising a re-run for all of them.
- **`bin/check-framework` and `bin/check-release` run under the project venv** when started by an
  older `python3`.
- Depends on `pw-core[cli]~=1.0.0`.

### Fixed

- **A deep MkDocs page URL ingests the whole site**: the probe reads the site root the page names
  instead of looking for the search index under the page.
- **More non-ASCII hosts are encoded as a browser encodes them**: one with uppercase letters
  (`bücher.EXAMPLE`) is lowercased and fetched, and one holding an emoji or a letter newer than
  Unicode 3.2 (`💩.example`) is IDNA-encoded. Only a host that might not encode as a browser
  encodes it is refused, which now includes one that 0.18.0 sent to another host (`a᠆b.example`
  to `ab.example`) or that is not a DNS name once encoded (an ideographic space).
- **An image refreshed in place is recorded at once**, so an image pass killed later cannot leave
  the new file under the old hash, where its ref would never settle.
- **`localize` takes more image refs**: one with a title (`![x](url "title")`) and an uppercase
  `<IMG SRC=…>` are downloaded and re-pointed, and one with an unreadable host or port
  (`https://[x/b.png`) is skipped instead of stopping the pass.
- **Redirects**: one to a non-ASCII path is followed, encoded as a browser sends it; one to a host
  a browser might send elsewhere (`faß.de`) is refused.

## [0.18.0] — 2026-11-01

### Changed

- **CI tests on Python 3.12, 3.13 and 3.14**, and the package lists all three as supported.
- **`bin/check-framework` refuses a bare `BeautifulSoup(...)` call in the package**; patterns
  parse HTML through `pagespring.patterns._soup.parse_html`.

### Fixed

- **An HTML source's attribute values read as written on Python 3.12**: a URL whose query has a
  parameter beginning with a legacy HTML entity name (`&reg=`, `&section=`, `&copy2;`) is no longer
  decoded to `®=`, `§ion=`, `©2;` when a pattern parses the page, and its image pass fetches the
  URL the source wrote. A manual staged on 3.12 picks this up when it is re-ingested, or
  renormalized from a kept `raw/`.
- **A URL holding a non-ASCII character is requested instead of crashing**: pagespring sends it as
  a browser does, with tabs and line breaks dropped, the ends trimmed, a non-ASCII host
  IDNA-encoded and any other character a request line cannot carry percent-encoded as UTF-8. A host
  a browser would encode differently, or a non-ASCII userinfo or port, is refused. An image URL
  that cannot be fetched is skipped like any failed image, so the rest of the image pass continues.
- **An image whose source answers `404` or `410` settles on its cached copy**: `localize` and
  `ingest --download-images` re-point its ref at the file already in `images/` instead of leaving
  it remote on every pass. Any other failure still keeps the ref remote for the next pass.
- **An image never settles on, or refetches into, another image's file**: a cached file is reused
  only while it holds the bytes its sidecar record names, and a download saved under a name an older
  record holds replaces that record, as after a renormalize drops `images/`.
- **One remote ref that never localizes no longer stops the orphan sweep**: an image pass deletes
  every file the deliverable no longer references, keeping only the file the sidecar records for
  each still-remote ref, which that ref can settle on.

## [0.17.0] — 2026-10-23

### Added

- **`pagespring.images.decode_ref`** decodes an image ref's numeric references (`&#38;`, `&#x26;`,
  with or without the `;`) and the named references HTML defines when they end in `;` (`&amp;`);
  any other `&`, such as a bare `&reg=` or an unknown `&copy2;`, stays as written. Every image
  fetch, local name and sidecar lookup uses it.

### Fixed

- **`audit` ignores escaped `<img>` markup in any deliverable, and markdown image syntax in an HTML
  one, when it looks for a broken image ref**: a local `src` counts only inside a real `<img>` tag
  and a local `href` only inside an SVG `<image>`, with tag and attribute names matched in any
  letter case, so `<IMG SRC=…>` is now checked and `<video src>`, `<source src>`, `data-src` or
  `data-href` is not. A markdown deliverable's code sample that holds a literal `<img>` tag or
  `![](images/…)` still counts. `localize`, `refresh`, `renormalize` and a re-ingest over a
  localized slug no longer take such text for a ref an image pass wrote, so a file whose hash
  differs and that holds only that text is damaged rather than unverifiable; a `](images/…)`
  target still counts in any kind.
- **An image ref in a markdown deliverable whose query has a parameter beginning with a legacy HTML
  entity name (`&reg=`, `&section=`, `&param=`, `&timestamp=`) is fetched as written** instead of
  decoding to `®=`, `§ion=`, `¶m=`, `×tamp=` and failing the image pass with a
  `UnicodeEncodeError`. One whose name decoded to ASCII (`&quote=` → `"e=`) was fetched from the
  wrong URL; it downloads once more under a new name. An HTML source is not fixed: on Python 3.12
  its parser decodes `&reg=` to `®=` before the image pass, which still fails on it.
- **Same-byte images each keep a provenance record naming the file their own ref points to**,
  including ones the localizer saved under a `-2`, `-3` name and ones whose refs hold an escaped
  `&amp;reg=` or `&amp;amp;` and differ in the rest of the query, so a re-localize reuses them and
  leaves the deliverable unchanged. A manual staged earlier records them the next time an image
  pass downloads them.

## [0.16.0] — 2026-10-21

### Changed
- Depends on `pw-foundation~=1.0` and `pw-core[cli]~=0.27.0` instead of `pf-core` (the framework's
  rename and split): imports are `pw_foundation.*` / `pw_core.*`, the pytest fixtures `pw_*`, the
  framework's env vars `PW_*`, the gate config `.pw-guards.toml`; `pw-setup` wires docs and rules.

### Fixed

- **A docs URL that serves a PDF is downloaded once**: `docs_probe` hands the bytes its probe
  fetched to `pdf_url` instead of downloading them again. A PDF past the text budget still
  downloads under the download budget, and one past the download budget is refused either way.
- **Remote images whose URLs differ only in the query get distinct, stable local names**
  (pw-core's query digest) instead of `-2`, `-3` in download order. Same-byte images among them
  each keep their provenance record, including ones whose extension is sniffed, so a refresh
  reuses them instead of re-downloading. Images already localized keep their names.

## [0.15.0] — 2026-10-05

### Added

- **`salesforce_knowledge` ingests Salesforce Experience Cloud help sites** — a
  topic URL (`/s/topic/0TO…`) stages every article filed under it in title
  order, an article URL (`/s/article/…`) that one article — read as a guest
  through the Aura API the page shells load them with.
- **`pagespring.http.post_form`**, for an endpoint that only answers a form POST;
  it never follows a redirect.
- **A PDF printed as 2-up spreads is staged one printed page per page.** Pages
  about twice as wide as the PDF's first unrotated page (1.8–2.2×), and as tall,
  are cut into their left and right halves by MediaBox/CropBox alone, so each page renders as it did
  on the spread; the outline and document info carry over. The cut is
  byte-reproducible, so `--if-changed` and `refresh` see an unchanged source as
  unchanged; a PDF whose cut is not reproducible, such as an AES-encrypted one, is
  staged as downloaded.
  `ingest` prints the spreads cut.
- **A Fluid Topics ingest warns when the portal's robots.txt disallows the API it
  reads**, then proceeds.

### Changed

- **Manifest schema v8 adds `spreads_split`**, the spread pages normalize cut;
  `pages` counts the deliverable after the cut.
- **`--keep-raw` keeps a cut PDF's download in `raw/`**, so `renormalize` can
  replay the cut. A PDF staged as downloaded still keeps no `raw/`.
- **pf-core pin raised to `~=0.26.0`.**

### Fixed

- **A zip member whose path leaves the archive root is refused** (exit 2), as a tar
  member already was, instead of being extracted under a rewritten name.
- **A Docsify `alias` pattern that could backtrack without end is skipped** with a
  warning (a quantified group, more than two quantifiers, more than two groups of
  alternatives, or a Python inline flag), instead of hanging the ingest past Ctrl-C.
- **`audit`'s `crawl_truncated` and the collapse refusal no longer blame the page
  cap** for a crawl cut short by a stall or an unreadable sitemap.
- **`status` sizes each column to its longest value**, so a long slug, file or
  pattern name no longer shifts the rest of its row.
- **`renormalize` refuses a `raw/` its manifest does not record as kept**, such as one an
  interrupted `--keep-raw` copy left partial, instead of re-staging a truncated manual.
- **`github_markdown` stages a repeated page once and resolves relative image refs**: a page
  byte-identical to one already staged is skipped,
  and a relative image ref points at the file's raw URL instead of resolving nowhere.

## [0.14.0] — 2026-10-04

### Added

- **`docs_probe` recognizes MadCap Flare HTML5 help** by the runtime attributes on
  every page, from its entry shell or any topic URL, and acquires the topics its
  TOC data lists in tree order, nested at their depth, with no crawl.
- **`docs_probe` recognizes Fluid Topics portals** by their app shell and reads
  the publication a `/r/` or `/reader/` URL names through the portal's API, in
  tree order. Inline images are bundled as files beside the deliverable.

### Changed

- **pf-core pin raised to `~=0.25.0`.**

### Fixed

- **`--if-changed` and `refresh` re-stage a bundled image whose bytes changed**
  under the same name; an unchanged deliverable no longer keeps the old image.
- **A Writerside topic skipped as a repeat, a duplicate or a failed fetch still
  heads the topics under it**, so they keep their nesting.

## [0.13.0] — 2026-09-30

### Added

- **`ingest --batch <file>`** ingests each URL or path in a file, one per line;
  blank lines and `#` comments are skipped. The ingest flags apply to every line,
  lines are paced, a failed line is reported and the batch carries on, and a
  repeated URL is skipped. No line takes over a slug an earlier line staged, even
  with `--replace`. One status line per URL, then a summary; exit 1 if any
  line failed, 2 if the file can't be read or holds no URLs, or if a URL or
  `--slug` is given beside `--batch`.
- **`docs_probe` recognizes more documentation platforms**, each acquired from
  the most complete ordered source it publishes:
  - **mdBook**: the whole book from `print.html`, else a crawl in TOC order.
  - **Writerside**: topics from `HelpTOC.json`, in TOC order and nesting; a
    starting page keeps its cards' one-line descriptions.
  - **Antora**: the one component version the URL names, in nav order, plus
    pages only the component's sitemap lists.
  - **Starlight**: the sitemap in sidebar order, scoped to the seed's locale.
  - **VitePress**: the server-rendered sidebars, the entry's section first.
  - **Docsify**: the raw markdown the sidebar files list (the one in each page's
    directory and above it), routed as the runtime routes it, `ext` included,
    with `:include` embeds inlined and `:omitFragmentLine` honoured. A page only
    another page's text links to is staged after it when it sits in a directory
    the sidebar covers; a dead link there is not a lost page.
  - **MediaWiki**: the seed page plus the pages it links to, through the action
    API.
  - **Docsy** without a Hugo generator tag goes to the Hugo crawl.
- **`sitemap_crawl`**: a URL naming a sitemap file (`sitemap.xml`,
  `sitemap-index.xml`, …) crawls the pages it lists under its directory and
  keeps each page's main content.
- **MathJax formulas keep their text**: a formula drawn as SVG glyphs is rebuilt
  as MathML (Writerside, and pages extracted as readable content).
- **VitePress and readable extraction flatten shiki code blocks** to plain text,
  keeping the language and line breaks.
- **`github_markdown` reads MDX**: `.mdx` files are listed beside `.md` (and a
  `/blob/` URL naming one is claimed), reduced to markdown with imports,
  exports and component tags dropped and their text kept. A directory's
  `index.md`/`index.mdx` leads it, and a page's front matter gives way to its
  `title` as the page heading (`.md` pages too).
- **`PAGESPRING_MAX_EXTRACT_BYTES`** sets a doc archive's extraction budget.
- **`refresh` takes several slugs, or `--pattern <name>` (repeatable)** to sweep
  only the slugs a pattern acquired, so the one-request PDF sources can be
  re-checked apart from the crawls. An unknown pattern name, slugs mixed with
  `--all`/`--pattern`, or a named slug with no readable manifest exits 2 before
  anything is fetched.
- **`classify --probe <url>`** names the route `docs_probe` would take — the
  evidence it matched and every generator tag — from the entry page and the
  probes the ladder needs, without crawling. Exit 2 when nothing recognizes
  the site, 4 when the fetch fails. An unrecognized site's refusal, from
  `ingest` too, names the generator tags the page carries.

### Changed

- **`docs_probe` reads every `<meta name="generator">` tag**, not just the
  first, so a platform that names itself after its framework (Astro, then
  Starlight) is visible to detection.
- **`docs_probe` follows a same-site `<meta http-equiv="refresh">` entry page**
  before detecting; a refresh inside `<noscript>`, or a delayed one (a session
  timeout), is not followed. A PDF reached through one, even one too large to
  read as a page, keeps no validators, so `refresh` re-fetches it.
- **The Hugo crawl** stages pages in the theme sidebar's order and caps after
  ordering, so a capped crawl keeps the first pages in reading order. It reads
  Docsy content from `div.td-content`, strips Docsy, Hugo Book and Geekdoc
  chrome, stages each URL spelling of a page once, skips a page with nothing to
  read, and drops a list page once every page it lists is staged.
- **`slug_from_host` drops a leading `wiki` label**, as it drops `docs` and `help`.
- **pf-core pin raised to `~=0.24.0`.** A validator probe (`refresh`, and the
  image re-check on a re-localize) also counts a 200 that carries the strong
  `ETag` it sent as unchanged, so a server that ignores conditional requests no
  longer forces a re-download.

### Fixed

- **A section URL on a site whose `llms.txt` sits above it stages that section**,
  not the whole index; the host match ignores `www.` and the scheme.
- **Link rewriting leaves indented code blocks as written**, and resolves a link
  whose label is a code span.
- **A leading `---` block is front matter only when it reads as YAML keys**, so a
  callout framed by rules (`Note: …`) keeps its text. Docsy's per-page
  `llms.txt` pointer is dropped.
- **An EPUB or doc-archive deliverable keeps its figures**: image refs naming
  archive members are copied into `incoming/<slug>/images/` and re-pointed (on
  `ingest` and a changed `renormalize`), a missing member audits as
  `broken_image_ref`, and the manifest records the images and their hash. In a
  markdown member every ref outside code is re-pointed, and an rst member's
  `image` and `figure` directives are bundled. An EPUB is titled from its OPF
  and leaves out its navigation document and Project Gutenberg's license
  boilerplate.
- **Links between EPUB or HTML-archive members point inside the deliverable**
  (`chapter.xhtml#x` becomes `#x`). An id an earlier member already holds is
  renamed, with the links to it, so each link lands in the member it names.
- **SIGTERM and SIGHUP stop a run cleanly** (exit 128+signal); an image pass cut
  short keeps its integrity record.
- **A killed image pass is told apart from damage**: `localize` records the pass
  as open in the manifest (an optional `image_pass_open` field; manifest schema
  v7) instead of clearing the hash, so a SIGKILL mid-pass resumes on the next run
  while a file changed anywhere else still refuses. `audit` reports an open pass
  as `localize_interrupted`.
- **Apple `lost` counts the union of fetch failures, TOC topics never saved and
  merge drops**, recorded in `raw/`, so `renormalize` can lower it. An Apple
  ingest with `--slug` checks the guide's own TOC.
- **Paligo topics drop their breadcrumb.**
- **OpenAPI parameter tables escape `|` and fold line breaks in every cell**, so
  a 3.1 type list (`integer | null`), a description containing a bar, or one
  with `\r\n` line endings no longer shifts or splits the row.
- **An unchanged re-fetch records the `ETag`/`Last-Modified` it was served**
  (`ingest --if-changed`, `refresh`), so a source that re-stamps an identical
  file answers the next refresh probe with a 304 instead of a full download.
- **`refresh` probes the stored validators of any PDF deliverable**, including
  one `docs_probe` found at an extensionless URL, instead of re-downloading it
  on every sweep.
- **`docs_probe` waits the polite delay between its last probe and the first
  request of the strategy it hands off to.**
- **`audit`'s `duplicate_source_url` matches every spelling of one source** the
  ingest guard treats as the same (`http://www.` and `https://` of one URL, a
  trailing slash, a fragment; a local file by resolved path).
- **A Hugo child sitemap over the size cap or with a damaged gzip body marks the
  crawl truncated** instead of failing the ingest, as an unreachable one does.
- **A Hugo or `github_markdown` page at a very long path stages** instead of
  failing the ingest on the file-name limit.

## [0.12.0] — 2026-09-14

### Changed

- **Relicensed to Apache-2.0** (was MIT). Releases through 0.11.0 stay under MIT;
  the change applies from this release forward.
- **A same-source re-ingest that finds far fewer pages than the staged manual is
  refused** (exit 2; `refresh` reports `failed`), keeping the manual. `--replace`
  accepts it; `COLLAPSE_KEEP_PCT` and `COLLAPSE_MIN_PAGES` tune the check. For a
  single-fetch source (PDF, doc archive, API spec) the message describes the
  re-fetched document, and the hint adds `--keep-raw` when the slug holds `raw/`.
- **Staging is atomic.** Re-ingest and `renormalize` write the new deliverable
  before clearing stale files, so a full disk or a kill keeps the previous one; an
  interrupted `--replace` takeover leaves the displaced manual under its manifest.
- **`localize <slug>` exits 2 when it refuses the slug.** `audit`'s `sha_unverified`
  warning advises re-ingesting with `--download-images`.
- **`ingest --download-images` prints this run's downloads apart from the total**
  in `images/`.
- **OpenAPI deliverables open with a `## Tags` section** for described tags, show
  request-body descriptions and 3.1 type lists (`string | null`). Postman
  deliverables fence raw bodies in their declared language and mark disabled
  parameters.

### Added

- **Swagger UI, Redoc and Scalar pages ingest the spec they name**, whether
  `docs_probe` or `api_spec` (a `/swagger-ui.html` or `/swagger/` path) claims the
  page. The page's `url` query picks the spec; otherwise Redoc/Scalar attributes,
  Swagger UI config documents (`configUrl`) and quoted spec URLs in the page or its
  initializer are candidates, never Swagger's Petstore demo. Each is proven to parse
  as OpenAPI; a page naming several parse-proven specs, or none, exits 2 listing
  what it found.
- **`docs_probe` ingests an OpenAPI document served from an extensionless path**
  (springdoc's `/v3/api-docs/<group>`) — one with a version and paths, not an API
  root that only links to its spec.

### Fixed

- **`apple_help` crawls the version-less topic links Apple's guides publish**, for
  the platform the URL names (`mac`, `ios`, `ipados`, `watchos`, …) or, for a URL
  naming none (`/guide/iphone/`), the platform and locale Apple redirects it to —
  including topic tokens with an underscore. A topic-page seed also fetches its
  release's welcome page for the outline and title, a locale seed stays in its
  locale, a crawl that captures no topic page exits 2 without staging, and TOC
  topics the crawl never saved count as `lost`.
- **`api_spec` refuses a body that is neither JSON nor YAML** (an HTML error page
  served in place of the spec) with exit 2 instead of a traceback.
- **`refresh --all` reports a slug whose refresh raises as `failed`** and sweeps on.
- **Image reuse keeps a cached image until its replacement is in hand**
  (`--download-images`, `localize`). An image the server doesn't confirm unchanged
  is fetched: identical bytes reuse the file, changed bytes replace it under the same
  name, and a failed fetch or a non-image body keeps the file and its record. Each
  probe and fetch is paced with the crawl delay. An interrupted image pass records
  every image that landed in `images.json`.
- **`docs_probe` reads the `llms.txt` nearest the URL's path**, so a docs subpath's
  own index wins over the site root's. It skips rendered-page fetches when a
  generator tag names a platform other than GitBook. GitBook acquisition — hosted
  `*.gitbook.io` sites and the `llms.txt` route alike — caps at 1000 pages
  (`truncated`). Every request on the spec and llms.txt routes is paced.
- **Markdown from llms.txt platforms is cleaned** (`gitbook`, `llms_txt`, the
  `docs_probe` llms.txt route): notes sending AI clients to an llms.txt index, YAML
  front matter (a leading `---` block that parses as a mapping), and top-level MDX
  `import`/`export` definitions outside code fences are dropped. Page-relative links
  resolve against the page URL — never inside code, and not in `llms-full.txt`.
- **`refresh`, `ingest --if-changed` and `renormalize` compare the file on disk**
  with its recorded hash: a missing or altered deliverable is re-staged rather than
  reported `unchanged`, and a 304 validator probe is trusted only for an intact one.
  A deliverable localized without a recorded hash is left in place.
- **`localize` refuses a deliverable that no longer matches its recorded hash**
  instead of recording the damage as verified; `--all` reports a slug with an
  unusable manifest and carries on. `renormalize` records the `lost` count
  normalize derives.
- **`archive_download` refuses unsafe or invalid archives with exit 2**: a
  declared size, member count or compression ratio over the extraction budget, a
  non-archive body, a corrupt archive, or a member escaping the extraction root.
  EPUB spine hrefs are percent-decoded, keeping chapter order.
- **Routing:** `github_markdown` claims only a repo root, `/tree/` and `.md`
  `/blob/` URLs, leaving release assets, `/raw/` files and source archives to their
  extension patterns; `readthedocs` leaves spec, archive and PDF file URLs to theirs
  and fetches a subproject URL's own build at its version; `pdf_url` claims only
  `.pdf` paths and Read the Docs PDF builds (`docs_probe` hands any other PDF to it,
  including one too large for the text budget); `zendesk_help` claims only paths
  starting `/hc/` on other hosts and exits 2 on a non-JSON API answer.
- **Crawl order and coverage:** Sphinx crawls stage pages in toctree order;
  `github_markdown` keeps `.MD` files and orders numbered files numerically; Hugo
  keeps `tags`/`categories`/`print` pages below the site root; Docusaurus keeps doc
  slugs that start like a version.
- **`microsoft_support` paces every sitemap page and article request**; a sitemap
  page that is not a `<urlset>` marks the crawl truncated, and a sustained 403
  block — confirmed by re-checking an article that loaded earlier (or the next one),
  since a restricted article also answers 403 — stops it with the unfetched articles
  counted as `lost`.
- **API spec rendering:** OpenAPI resolves `$ref` request bodies and path items and
  ignores wrong-typed fields instead of crashing; Postman renders folder and
  request descriptions, query parameters, path variables, and every body mode.

## [0.11.0] — 2026-08-30

### Changed

- **Slugs fold to at most 100 characters**, trailing dash trimmed — derived
  slugs and `--slug` alike. A source whose title exceeds the cap ingests instead
  of dying on the filesystem's name limit; it stages under the truncated name.
- **`--if-changed` answers `unchanged` only while the deliverable it describes is
  on disk.** A slug that lost its file re-stages.
- **A local-path ingest records the resolved absolute path as `source_url`.**
  `refresh` replays that value and the slug-takeover guard compares it, neither
  of which a bare relative path survives. Manifests from earlier versions keep
  their literal argument; the next refresh rewrites it.
- **`archive_download` picks the deliverable's kind by which member family
  carries the archive.** A markdown collection shipping one `search.html` stays
  markdown, and packaging files (`README`, `LICENSE`, …) don't count toward the
  text family. `pages` counts the family that won.
- **`microsoft_support` refuses a crawl that captured no article** (exit `2`).
  Nothing is staged, so the previous deliverable survives.
- **`github_markdown` accepts `/blob/` URLs**: a blob naming a `.md` file scopes
  the crawl to that file's directory on that branch. A blob naming anything else
  is declined, so a spec, PDF or archive committed to a repo routes to its own
  pattern.
- **A `github_markdown` ingest scoped to a subdirectory slugs as
  `<owner>-<repo>-<subdir>`**, path separators folded to `-`. A last segment alone
  collides: `docs` for every repo that keeps its manual there, `guide` for both
  locales of `docs/<lang>/guide`. An unscoped repo ingest still slugs as
  `<owner>-<repo>`.
- **`audit` reads a deliverable as localized only when it carries a local image
  ref**, not from `images/` existing — a re-ingest keeps that directory while
  staging a fresh un-localized file, whose `sha256` still describes what is on
  disk.
- **pf-core pin raised to `~=0.22.0`.**

### Fixed

- **A local archive ingests from disk.** `archive_download` claims any path
  carrying an archive suffix, a bare path or `file://` URL included, but read it
  through the fetcher — which refused on scheme. A path naming no file now says
  which file it could not find.
- **A directory entry URL no longer scopes one level too high** in ClickHelp,
  Paligo and Hugo: the last path segment is dropped only when it names a file, so
  a seed like `…/docs/manual` keeps its scope instead of 404ing every fetch.
- **A GitBook site reached through `llms.txt` keeps the slug and title
  `docs_probe` derived**, so a custom domain no longer folds to its generic host
  label and collides with every other `help.`/`docs.` site.
- **`github_markdown` percent-encodes the raw fetch URL**, so a file whose name
  carries a space or a non-ASCII character is fetched rather than dropped.
- **A README below the repo root is staged as content** — it is that directory's
  index page. The other meta names (`LICENSE`/`CONTRIBUTING`/`CHANGELOG`/
  `documentation.md`) are excluded at **any** depth, so a vendored license, a
  per-package changelog or a nested nav file stays out of the deliverable.
- **A Sphinx crawl stages one copy of a page reachable under two URLs** — a
  directory URL and its `index.html`, or a redirect alias.
- **`apple_help` counts a topic dropped during the merge as `lost`**, so `pages`
  no longer describes topics the deliverable does not carry.
- **The Microsoft Support sitemap walk ends on a `<loc>`-less 200** — a soft-404,
  CDN error page or WAF interstitial — and stops at a page cap, reporting
  `truncated` when it hits one.
- **Zendesk bare (`/hc/de`) and regional (`/hc/es-419`) locales are recognized**
  instead of silently serving `en-us`.
- **EPUB spine hrefs resolve against the OPF's own directory**, and two chapters
  sharing a basename in different folders both reach the deliverable.
- **An OpenAPI spec whose `paths:` is empty or a list renders** instead of
  raising: an explicit `paths:` with nothing under it parses as `None`, not as a
  missing key.
- **MkDocs lead-in dedup uses the first section that carries text**, so a heading
  followed straight by a sub-heading no longer leaves the intro duplicated.
- **`read_manifest` returns `None` for a parseable non-object and for undecodable
  bytes**, so a corrupt manifest meets the same guards as a missing one instead
  of raising past them.
- **Image case-normalization and unchanged-image reuse write the deliverable
  atomically**, so a kill mid-write cannot truncate it.

## [0.10.0] — 2026-08-26

### Added

- **`ingest --replace`** takes over a slug already holding a different source,
  deleting that manual along with its image cache and manifest.
  `run_ingest(replace=...)` is the API equivalent.
- **`PAGESPRING_ENV_FILE`** names the `.env` settings resolve from. Without it
  an installed, non-editable CLI resolves to the directory containing
  site-packages, where no `.env` exists, so `.env`-sourced settings silently
  fell back to their defaults (exported environment variables always applied).
  A missing override file logs a warning instead of silently no-opping. The
  working directory is never searched: every key in the resolved file enters the
  process environment, so an adjacent project's `.env` would be adopted whole.

### Changed

- **Python 3.12 is the floor** — `requires-python >=3.12`, following pf-core.
  A 3.11 install of 0.10.0 is unresolvable; stay on 0.9.x for 3.11.
- **A re-ingest whose slug collides with a different source is refused** instead
  of replacing it, exiting `2`. Remote URLs are compared canonically, so a
  respelled re-ingest of the same source still proceeds; local paths and
  `file://` URLs are compared as resolved filesystem paths. A slug dir holding
  content with no readable manifest is refused (an empty one is staged into as
  usual). `--if-changed` reports `unchanged` only for the source the slug
  already holds. Callers relying on the old clear-and-restage must pass `--slug`
  or `--replace`.
- **`audit` reports `sha_unverified` (warning) where it used to report
  `sha_mismatch` (error)** for a deliverable whose image pass recorded no
  `localized_sha256` — an ingest killed mid-pass. `audit --strict` therefore
  exits `0` on such a slug where it previously exited `1`; the finding is
  reported either way. Page loss renders as `<1%` and `>99%` at the ends rather
  than rounding to `0%` or `100%`.
- **A corpus sweep survives one unreadable slug dir.** `audit --all`, `refresh
  --all` and `status` skip a manifest missing required fields and report the
  rest, instead of aborting the whole sweep on it.
- **pf-core pin raised to `~=0.20.0`** — for `canonical_url`, which the
  slug-collision check compares source URLs with. pf-core 0.20.0 requires
  Python 3.12, which is what moves this package's floor.

### Fixed

- **EPUB 3 content documents are recognized.** `.xhtml` counts as an HTML member
  in an EPUB container (an OPF package document or an `application/epub+zip`
  mimetype member), so spec-named chapters are staged in spine order. Other
  archives are unaffected: a `.md` collection carrying a stray `.xhtml` keeps its
  markdown. The archive kind-sniff is also case-insensitive.
- **A one-operation API spec no longer audits as a collapsed crawl.** `api_spec`
  declares `single_fetch` — the marker `audit` and `refresh` read for a
  deliverable derived from exactly one URL — so `single_page_crawl` no longer
  applies to it.
- **Image provenance no longer claims an earlier run's file.** The hash join
  skips files already on disk before this run's downloads — whatever state the
  sidecar is in — and leaves an ambiguous multi-candidate match unrecorded.
- **A localized deliverable with no recorded hash no longer audits as `ok`.** It
  reports `sha_unverified` when its bytes have diverged from the staged
  `sha256`; whether an image pass ran is read from `images/` existing rather
  than the image count.
- **`llms-full.txt` is read as content, not as an index.** Its body is the
  deliverable (one page, `single_document`). Routing keys on the URL's path
  basename, so a query string, fragment, or case change no longer sends it to
  `docs_probe` for a site crawl. Its slug now folds in the host, so two vendors
  publishing at the same path no longer collide — **an `llms.txt`/`llms-full.txt`
  slug ingested under 0.9.x will re-ingest to a new directory**; delete the old
  one, or `audit --all` reports `duplicate_source_url` on both.
- **A section base URL matches on path boundaries, not string prefixes.** An
  `llms_txt` section seed no longer absorbs a sibling section sharing its prefix
  (`/guide` pulling `/guide-advanced/*`), and an uppercase host matches its
  lowercase links instead of staging nothing.
- **An interrupted ingest no longer locks its slug.** The manifest is written
  before the deliverable is copied, so a run killed mid-copy leaves provenance
  and the same URL can simply be re-ingested.

## [0.9.0] — 2026-08-07

### Added

- **Three new source shapes** — `docs_probe` recognizes **SCHEMA ST4** (Quanos)
  HTML manuals by content tells, walking `js/treedata.json` and fetching only
  the tree's leaves; **WordPress** by generator meta or the `wp-json` link its
  head declares, acquiring one post through that endpoint; and **Asciidoctor**
  by generator meta, taking either a single self-contained file or a crawl of
  the sibling `.html` pages sharing the entry page's directory.
- **Every fetch carries a size cap**, with separate budgets for text fetches
  (HTML, sitemaps) and binary downloads (PDFs, archives, images). The cap bounds
  the decoded body as well as the wire read, so an oversized or compressed
  response fails the acquire rather than exhausting memory as it inflates.
  `PAGESPRING_MAX_TEXT_BYTES` and `PAGESPRING_MAX_DOWNLOAD_BYTES` override the
  defaults — see `.env.example`.
- **`bin/check-framework`** refuses code that hand-rolls what pf-core provides —
  banned imports, builtin raises in library code, `os.environ` reads, non-atomic
  JSON writes. Runs in `bin/lint`, pre-commit and CI; each failure names its
  replacement, and an exemption is per file with a stated reason.

### Changed

- **Manifest schema v6** — adds `single_document` (the source is one article
  rather than a crawled index, so `audit`'s `single_page_crawl` check treats a
  `pages: 1` deliverable as correct), `kept_raw` (`raw/` was staged, so
  `renormalize` can replay offline), `lost` (pages discovered but never staged),
  and `localized_sha256` (the deliverable's hash after an image pass re-pointed
  its refs). `kept_raw` is read from the staged directory, not the flag.
  `status` marks those slugs `raw`. All additive; read them with `.get`.
- **`--keep-raw` is ignored for PDF deliverables.** `pdf_url.normalize` returns
  the downloaded file unchanged, so a kept `raw/` would duplicate the staged
  PDF without enabling anything.
- **pf-core pin raised to `~=0.18.1`.** TLS verification is now pinned on per
  `Fetcher`, so pf-core's process-wide `PF_VERIFY_TLS` (legacy
  `URL_CHECK_VERIFY_TLS`) can no longer disable certificate checks for an
  ingest. `ClientError` — raised for a malformed, truncated, or over-cap body —
  is reported as an acquire failure rather than a traceback. 0.18 also stops the
  localizer skipping an extensionless CDN ref whose basename carries a dot.

### Fixed

- **Responsive images reach the localizer.** Normalize reduces every
  `<picture>`, `srcset`/`data-srcset`, and `data-src` to a plain `<img src>`
  before absolutizing. A base64 spacer in `src` yields to the real image in
  `data-src`; a `<source media="(not all)">` variant yields to the rendered
  `<img>`, dropping the `originalimagename` build attribute with it. An `<img>`
  with no usable reference is dropped rather than staged empty.
- **The widest available rendition is downloaded.** Candidates are ranked by
  declared width — a `srcset` `w`/`x` descriptor or a CDN sizing parameter
  (`wid=`, `width=`). An already-localized ref is never swapped back to remote.
- **Image URLs are unescaped before fetching**, so a ref carrying `&amp;`
  resolves with its CDN sizing parameter intact.
- **`localize` is an explicit no-op for PDF deliverables** — a PDF carries its
  images inline. `localize --all` no longer aborts on the first PDF slug.
- **`audit --all` and `refresh --all` over an empty or missing `incoming/` exit
  `2`**, with a message naming the path they looked in.
- **The Asciidoctor crawl honours `CRAWL_STALL_AFTER_S`** like the other
  queue-driven crawls; a stalled crawl is marked `truncated`.
- **`manifest.json` and the image sidecar are written atomically.** The manifest
  is written before the image pass and kept through a re-ingest's clear, so an
  interrupted run still leaves provenance.
- **Every slug-taking command folds its argument** through one resolver
  (`pagespring.paths.slug_dir`) — `renormalize`, `localize`, `refresh` and
  `audit` included. A slug that folds to nothing exits `2`.
- **`ProgressWatchdog` raises `InvalidInputError`** on a negative window, not
  `ValueError`.
- **Every derived slug is folded, not just a `--slug` override.** A
  pattern-derived slug is passed through `slugify`; one that folds to nothing
  exits `2`. The slug names the directory an ingest clears, so a
  remote-controlled `..` is refused. A slug staged unfolded renames its
  directory on re-ingest.
- **Pages lost mid-crawl are recorded and audited.** Crawl patterns count pages
  discovered but never staged into `lost`, the manifest carries it, and `audit`
  reports `pages_lost` as an error. A page that fetches but yields no content
  container counts too. Losses nothing can enumerate set `truncated` instead: a
  Microsoft Support sitemap that 403s mid-pagination, an unreadable Hugo child
  sitemap, and OpenStax's next-link chain, where a dead link strands every page
  after it.
- **`ingest --download-images` is idempotent** — it shares one image pass with
  `localize`, including the sidecar-reuse probe and the orphan sweep.
- **A localized deliverable is integrity-checked.** `audit` checks
  `localized_sha256` once `images > 0`. `localize_incomplete` is gated on
  `images/` existing rather than on a non-zero count, and counts remote refs
  itself rather than through the localizer's matcher, so a ref the localizer
  declines to download is still reported.
- **Reusing a cached image rewrites only whole refs**, so a URL containing
  another image's URL as a prefix is left alone. The conditional-GET probe sends
  the decoded URL the stored validators describe, so a ref carrying `&amp;` can
  304.
- **`docs_probe` requires a real Sphinx tell** — a `_static/` asset path
  anywhere in the document no longer routes a site to the Sphinx crawler.
- **Raw filenames are flattened in `_st4` and `_clickhelp`** — path separators
  are dropped from the remote-controlled id the filename is built from.
- **GitBook logs a failed rendered-page fetch** — the page's text still
  converts, but its image refs stay unresolved.
- **Local image names are case-stable** — two URLs differing only in case
  resolve to one file, as they do on a case-insensitive filesystem.
- **New audit check `broken_image_ref`** — an `images/<name>` ref whose file is
  missing, which the remote-ref count cannot see.
- **`zendesk_help` declines article attachments.** `/hc/…/article_attachments/`
  URLs are binary files; they fall through to `docs_probe`, which routes them by
  content.
- **A Zendesk article URL scopes to that article** instead of paging the whole
  help center. Single-article ingests slug as `<host>-<article>` and set
  `single_document`.

## [0.8.0] — 2026-08-01

### Added

- **Four new source shapes** — `docs_probe` recognizes **Hugo**, **ClickHelp**, and
  **Paligo** by content (none emit a generator tag), and a top-level
  **`adobe_helpx`** pattern acquires helpx.adobe.com product guides from their
  TOC index.
- **Image sidecar** — `incoming/<slug>/images.json` records each localized
  image's source URL, validators, and sha256. `localize` reuses unchanged images
  via conditional GET, replaces changed ones, and prunes orphans once a document
  is fully localized; the CLI reports reused/pruned counts.
- **Re-ingest keeps the image cache** — `images/` and the sidecar survive
  re-ingest and `refresh`, so unchanged images are not re-downloaded. A re-ingest
  still resets `images` to 0 and restores absolute refs; re-run `localize`.
- **Crawl liveness** — queue-driven crawls bail when no page lands for
  `CRAWL_STALL_AFTER_S` (`0` disables) instead of hanging on a trickling server.
  A stalled crawl is marked `truncated`.
- **Real PDF page counts** — `pages` on a PDF deliverable is the document's page
  count, not the file count. `None` when a PDF is unreadable.
- **New audit checks** — `crawl_truncated`, `single_page_crawl`, and the
  corpus-level `duplicate_content` / `duplicate_source_url`, which compare slugs
  against each other and so require `--all`.
- **`pdf_url` rejects non-PDF payloads** (magic bytes) — a "PDF" URL that
  redirects to an HTML landing page exits 2 instead of staging a fake `.pdf`.
- **`zendesk_help`** can scope a crawl to a section or category URL;
  **`github_markdown`** detects truncated listings; **`apple_help`** dedups the
  two URL forms of one topic.

### Changed

- **Manifest schema v5** — `truncated` added (v4); `convert_recipe` removed (v5,
  the first non-additive change). pagespring records what a source is; pagespeak
  decides how to convert it. `pagespring patterns` lists names only.
- **Deliverables carry no scripts, styles, or site chrome** — normalizers strip
  `<script>`/`<style>`/`<noscript>`, and the per-page furniture each source
  appends: Adobe's feedback widget, pagination, social share, promo cards and CTA
  footer; Apple's PDF download block; Hugo's sidebar nav; Zendesk's
  author-supplied embeds.
- **`docs_probe` routing** — PDF payloads hand off to `pdf_url`, and the
  ClickHelp and Paligo content tells are checked before the generator sniff.
- **`adobe_helpx` declines `.pdf` URLs** so helpx PDFs keep routing to `pdf_url`.
- **pf-core pin raised to `~=0.15.1`**; new runtime dependency `pypdfium2`.

### Fixed

- **`_hugo` crawled `/categories/` and `/tags/`** — Hugo's generated taxonomy
  list pages are indexes of a manual, not part of it, and each duplicated the
  home page.
- **`_mkdocs` emitted every page twice** — the search index's page-level record
  repeats the text of each of its sections; only the lead prose is kept.
- **`archive_download` produced invalid, mis-ordered output** — members were
  concatenated as whole standalone documents in lexical filename order. Now one
  document, in EPUB spine order where an OPF is present.
- **`llms_txt` / `gitbook` silently dropped pages** — a URL whose `.md` sits in
  the fragment is an in-page anchor, not a page; it was fetched and counted, then
  skipped by normalize's `*.md` glob.

## [0.7.0] — 2026-07-24

### Changed

- **`pagespring.http` is a shim over `pf_core.fetch`** — unchanged public names,
  signatures, and defaults (`fetch_text`, `fetch_bytes`, `fetch_bytes_meta`,
  `not_modified`, `Validators`, `polite_sleep`), with the `PAGESPRING_UA` identity
  and the polite crawl delay still owned here. Raw `urllib` exceptions keep
  propagating, so patterns still branch on `HTTPError.code`.
- **Fetched URLs are SSRF-guarded** — private, loopback, link-local, and
  unresolvable hosts are refused before any request goes out, on the initial URL
  and on every redirect hop (redirects are now walked explicitly). A refused URL
  raises `InvalidInputError` → CLI exit 2; `URL_FETCH_ALLOW_PRIVATE=1` opts out
  for a deliberately internal source.
- **`pagespring.images` is a shim over `pf_core.fetch.images`** —
  `download_images` and `count_remote_images` keep their signatures, naming
  scheme, and file-as-ledger resume; deliverable and image writes are now atomic.
  Localizer log events are `doc_images_localized` / `image_localize_failed`.
  Refs with a non-image extension (`.bmp`, `.tif`, `.tiff`) are no longer
  localized, and no longer counted as remaining.
- **pf-core pin raised to `~=0.13.0`** — for the fetch core and image localizer.

### Fixed

- **Image localization no longer rewrites bare image URLs in prose** — only
  markdown `](…)` and `<img src=…>` refs are retargeted, so a doc that quotes or
  links an image URL in its text keeps it intact.

## [0.6.0] — 2026-07-20

### Added

- **`ingest --slug <name>`** — override the derived slug (folded to
  kebab-case); names the `incoming/` dir and the deliverable file.
- **Stage-time duplicate detection** — an ingest whose content is
  byte-identical to another slug's manifest warns
  `content identical to incoming/<other>/` (still staged; the warning is the
  signal). Result field `duplicate_of` carries it for library callers.

### Changed

- **`refresh` pins the recorded slug**: the re-ingest is forced into the
  existing slug, so a retitled source or a `--slug` override refreshes in
  place instead of staging a duplicate dir. The `moved` outcome is retired.
- **The deliverable always stages as `<slug>.<ext>`** regardless of what the
  pattern's normalize named its output (patterns that name files at acquire
  time can't see a `--slug` override).
- **pf-core floor raised to `~=0.11.0`** — tracks the current minor line; no
  new APIs consumed (the suite already runs against 0.11.0).

## [0.5.0] — 2026-07-19

### Added

- **`audit [<slug>|--all] [--strict]`** — deterministic $0 checks over staged
  deliverables (read-only; no network, no LLM). Errors: missing manifest,
  missing/empty deliverable, sha mismatch on an un-localized file. Warnings:
  unfinished localize (remote refs remain), multi-page deliverable with zero
  headings. Report-only by default; `--strict` exits 1 on any error-level
  finding to gate the pagespeak hand-off.
- **`llms.txt` at the repo root** — AI-discovery index of every shipped doc
  (completeness enforced by `tests/test_llms_txt_index.py`).

## [0.4.0] — 2026-07-19

### Added

- **`refresh [<slug>|--all]`** — re-check ingested manuals against their
  recorded sources and re-stage what changed. One outcome line per slug
  (`changed` / `unchanged` / `moved` / `failed` / `skipped`) plus a summary;
  per-slug failures don't stop the sweep; the kept-raw property survives a
  refresh. Exit `1` when any slug failed, `2` when a named slug can't be
  refreshed.
- **Conditional-GET fast path.** `pdf_url` and `archive_download` acquires now
  record the response's `ETag`/`Last-Modified` (manifest schema v3, additive);
  `refresh` probes those sources with one conditional GET and a definitive 304
  skips the re-download entirely. Crawl sources always re-crawl — an entry
  page's validators prove nothing about the rest of a site.

## [0.3.0] — 2026-07-19

### Added

- **`renormalize <slug>`** — re-run the pattern's current normalize against the
  kept `incoming/<slug>/raw/` and re-stage the deliverable, with no re-crawl
  (requires an ingest made with `--keep-raw`). Byte-identical output re-stages
  nothing and reports `unchanged`; changed output replaces the deliverable and
  refreshes the manifest's content facts (localized-image count resets — re-run
  `localize`). Exit `2` when the slug/raw/pattern precondition fails, `3` on
  empty output (prior deliverable survives).
- **Manifest schema v2: `title`.** The manifest now records acquire's source
  title, so a `renormalize` replay reproduces the deliverable's heading instead
  of degrading it to the slug. v1 manifests (no `title`) replay with the
  slug-fallback heading.

## [0.2.0] — 2026-07-19

### Changed

- **Slug folds unified on pf-core's `slugify`** (pf-core floor raised to
  `~=0.9.0`): `pdf_url`, `archive_download`, `github_markdown`, `api_spec`,
  and `zendesk_help` share one fold. ASCII inputs slug identically;
  accented input folds to ASCII (`Café` → `cafe`).

## [0.1.2] — 2026-07-15

### Changed

- **README** — add a PyPI version badge and switch the docs and pf-core links to
  absolute URLs so they resolve on the PyPI project page.

## [0.1.1] — 2026-07-12

### Fixed

- **Microsoft 365 pattern** — article images served as relative `media/…`
  paths (e.g. Sway, Publisher) are now made absolute against the article URL,
  so the deliverable's asset refs resolve and `--download-images` can fetch them.
- **Microsoft 365 pattern** — a throttle (403) or network error while
  paginating a product sitemap now logs `microsoft_support.sitemap_error`
  rather than silently truncating the article catalog; the expected
  end-of-pagination 404 stays quiet.

## [0.1.0] — 2026-07-12

Initial public release.

- **Pipeline** — `ingest <url>`: classify → acquire → normalize → stage ONE
  clean HTML/markdown/PDF deliverable with absolute asset URLs under
  `incoming/<slug>/`, plus a `manifest.json` provenance record (source URL,
  pattern, `convert_recipe`, page count, `sha256`, ingest time).
  `--keep-raw`, `--download-images`, and `--if-changed` (skip re-staging when
  the re-fetch normalizes byte-identical) flags.
- **Source patterns** — Apple support User Guides, GitBook (hosted +
  custom-domain via llms.txt), `llms.txt` docs sites, Read the Docs (PDF build
  with Sphinx-crawl fallback), GitHub markdown repos, Zendesk Help Centers,
  Microsoft 365 support, OpenStax textbooks, OpenAPI/Swagger specs + Postman
  collections (URL or local file), direct PDF links, doc archives
  (zip/tar/epub), and a content-probing `docs_probe` catch-all
  (MkDocs/Docusaurus/Sphinx generator sniffing). List them live with
  `pagespring patterns`.
- **CLI** — `ingest`, `localize` (resumable post-hoc image download,
  `--all`), `patterns`, `classify`, `status`.
- **Polite fetching** — stdlib `urllib` only; identifying
  `pagespring/<version>` User-Agent (`PAGESPRING_UA` override), 429
  `Retry-After` honored, backoff on 5xx, paced crawls, size caps that warn
  when they truncate.
- **Exit codes** — `2` unrecognized source, `3` empty normalize (nothing
  staged; a prior deliverable survives), `4` fetch failure during acquire.
