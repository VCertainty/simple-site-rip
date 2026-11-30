# Custom site modules

gallery-dl supports 300+ sites out of the box. For a site it doesn't support, you can add a
small Python file here (`config/extractors/<site>.py`). Simple Site Rip tells gallery-dl to load
every `.py` file in this folder at each start (the `module-sources` setting in
`config/gallery-dl.conf`), on top of all built-in sites.

## Writing one

A module defines classes based on gallery-dl's own extractor classes. The smallest useful
example - one page of a "chapter" whose images are `<img class="page" src="...">`:

```python
from gallery_dl.extractor.common import ChapterExtractor
from gallery_dl import text

class ExampleChapterExtractor(ChapterExtractor):
    category = "example"                     # folder name and settings section
    root = "https://example.com"
    pattern = r"(?:https?://)?(?:www\.)?example\.com(/read/[^/?#]+/\d+)"
    example = "https://example.com/read/SERIES/1"

    def metadata(self, page):
        return {"manga": text.extr(page, "<h1>", "</h1>").strip(), "chapter": 1, "lang": "en"}

    def images(self, page):
        return [(url, None) for url in text.extract_iter(page, '<img class="page" src="', '"')]
```

Test it without the app:

```
python\python.exe -m gallery_dl -X config\extractors -g "https://example.com/read/SERIES/1"
```

* `-g` prints the image addresses instead of downloading.
* Look at gallery-dl's built-in extractors (`python/Lib/site-packages/gallery_dl/extractor/`)
  for many more examples - series pages (`MangaExtractor`), galleries (`GalleryExtractor`),
  logins and cookies.
* gallery-dl is GPL-2.0; a module that builds on it is best shared under GPL-2.0 too.
* Respect each site's terms of service.
