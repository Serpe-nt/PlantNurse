# Reference images: licence research (T51)

**Status: no source is adopted. The licence decision belongs to the owner.**

No image is committed. No image has been downloaded. `manifest.toml` lists no file. The identification cases of
the reference set (30 images of common houseplant genera, top-three candidates must contain the true genus) are
marked `blocked` in `tests/ai/reference/set/identify.json` until the owner adopts a source below, or another.
`scripts/fetch_reference_images.py` refuses to run while no source is adopted.

What would be done with an image: it is downloaded to a git-ignored folder, sent as a photo in a request to the
Anthropic API during a live run (`scripts/run_live_eval.py --approved`), and compared with its genus label. It is
not republished and the repository does not hold it. The notes below are the dev's reading of the pages on
2026-12-03; they are not legal advice.

## Candidates

### 1. Wikimedia Commons, one file at a time (best fit for a small labelled set)

- Page: https://commons.wikimedia.org/wiki/Commons:Licensing and
  https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia
- Quoted: "Wikimedia Commons only accepts free content". "Republication and distribution must be allowed."
  "Commercial use of the work must be allowed." "Acknowledgment of all authors/contributors of a work may be
  required." "Publication of derivative work under the same license may be required." "non-commercial and/or
  non-derivative content cannot be uploaded to Wikimedia Commons."
- Reusing page: "if you modify the work, your modifications must also be similarly freely licensed"; "the file's
  license requires you to license derivatives in a certain way, be sure you comply with this."
- Assessment: every file has its own licence (CC BY, CC BY-SA, CC0 or public domain); the licence of each file
  must be recorded in the manifest, with author and file page URL. Sending an unmodified file to an API for
  scoring is a use all those licences allow, provided the credit is kept in the manifest. Share-alike binds only
  adaptations that are shared, and nothing here is shared. Needs a person to pick about 30 files and read each
  file page (genus label from the file's own category). Not done: it needs the owner's choice of files.

### 2. iNaturalist Open Data (research-grade observations, AWS)

- Pages: https://registry.opendata.aws/inaturalist-open-data/ and
  https://github.com/inaturalist/inaturalist-open-data/blob/documentation/Metadata/README.md
- Quoted: the registry lists the licence as "Creative Commons or Public Domain (CC0), varying by image."; the
  metadata documentation says "All photos in the dataset have open licenses (e.g. Creative Commons) and
  unlicensed (CC0 / public domain)".
- Assessment: licence varies per photo, and the pages do not say which Creative Commons variants occur or what
  the terms of use are. The licence column of the photo metadata must be filtered to CC0 and CC BY (and CC BY-SA
  at most), never to NC or ND variants. Labels are community identifications ("research grade"), which is a
  weaker label than a botanist's but is independent of this bot. Large download tools; many houseplants are
  photographed in the wild or in gardens, not indoors. Not adopted.
- Unassessed: https://www.inaturalist.org/pages/terms answered HTTP 403 to the dev's fetch, so the terms of use
  were not read. The owner should read them before adopting.

### 3. Pl@ntNet-300K (CC BY 4.0, Zenodo)

- Page: https://zenodo.org/records/5645731 and the paper https://arxiv.org/abs/2106.04344
- Quoted: Rights: "Creative Commons Attribution 4.0 International". "Please cite the above reference for any
  publication using the dataset."
- CC BY 4.0 deed (https://creativecommons.org/licenses/by/4.0/): "copy and redistribute the material in any medium
  or format for any purpose, even commercially." "You must give appropriate credit, provide a link to the
  license, and indicate if changes were made."
- Assessment: a single clear licence for the whole dataset. But it is 1,081 species of plants photographed by
  users of the Pl@ntNet app, mostly wild and garden species of Europe; few houseplant genera. Labels come from the
  app's own identification pipeline plus community votes, which is not independent of an identification model.
  Probably too few houseplants. Not adopted.

### 4. Open Images V7 (images listed as CC BY 2.0)

- Page: https://storage.googleapis.com/openimages/web/factsfigures_v7.html
- Quoted: "The annotations are licensed by Google LLC under CC BY 4.0 license." "The images are listed as having a
  CC BY 2.0 license." "we make no representations or warranties regarding the license status of each image" and
  "you should verify the license for each image yourself."
- Assessment: the images carry no warranty of their licence, and the labels are classes such as "houseplant",
  not genera. Not suitable for a genus test. Not adopted.

### 5. GBIF media

- Page: https://www.gbif.org/terms/data-user answered HTTP 403 to the dev's fetch, so its terms were not read.
  GBIF media are the same iNaturalist and herbarium photographs with per-record licences. Unassessed. Not adopted.

### Not looked at

Flickr Creative Commons groups, Pexels and Unsplash (their licences are not Creative Commons and restrict some
uses), the Plant Village and Oxford Flowers datasets (not houseplant genera), commercial stock libraries.

## What the owner decides

1. Whether any of these (most likely candidate 1, about 30 hand-picked Commons files) is acceptable.
2. Who picks the files, and who checks each licence against its file page.
3. Whether attribution is kept only in `manifest.toml` (a private evaluation use) or also in the report.

Until then the identification part of the reference set is blocked, and the report says so.

## Rules this folder keeps

- An image enters `manifest.toml` only with its file URL, expected genus, author, licence name and licence URL.
- A licence that restricts commercial use or derivatives (any NC or ND variant) does not qualify.
- Nothing is committed here except `LICENCE.md` and `manifest.toml`; downloaded images go to a git-ignored folder.
