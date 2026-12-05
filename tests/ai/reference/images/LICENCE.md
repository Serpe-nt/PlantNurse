# Reference images: Wikimedia Commons, adopted list (T51)

**Status: adopted by the owner on 2026-12-04: Wikimedia Commons, all 33 files of `manifest.toml` as proposed
(`status = "adopted"`).** After the first live identification run the lead removed three of them (below): 30 files
remain in `manifest.toml`.

**Resized thumbnails are used.** Wikimedia answers 429 to bulk requests for full-size originals, so the downloader
asks the Commons API (`prop=imageinfo`, `iiprop=url`, `iiurlwidth=1920`, a standard thumbnail step, the largest
at or below 2560 px) for each file's thumbnail URL and downloads that; a file narrower than 1920 px is served at its
original size. A thumbnail is a resized copy of the same file, so the licence, author and attribution in
`manifest.toml` apply unchanged. It is saved under the original file's name.

No image is committed. `scripts/fetch_reference_images.py` downloads them, one at a time, to the git-ignored folder
`data/reference_images/<genus>/<file name>` (it refuses any status but `adopted`, skips files already present,
and refuses a response that is not image/jpeg or image/png or is over 25 MB). The identification cases of the
reference set (top-three candidates must contain the true genus) are read from the manifest. A replay on a
checkout without the downloaded images skips them and says so; a live run needs them.

## Selection rules (the owner's, 2026-12-04)

- Source: Wikimedia Commons only, hand-picked, read through the Commons API (`prop=imageinfo`, `extmetadata`),
  no image downloaded to make the list.
- Licences accepted: CC0, public domain, CC BY and CC BY-SA (any version). Rejected: GFDL-only, any NC or ND
  variant, and any file whose licence name or licence URL is missing or unclear (three public-domain files
  without a licence URL were rejected for that).
- Photos: about 30 or more, at least 12 genera of the seed table, each a whole potted or indoor plant; no
  herbarium sheets, no close-ups of one flower, no landscapes where avoidable.
- Genus label: from the file's own Commons category (`category` in the manifest), never from the dev's guess.
- Per file the manifest records: file page URL, direct file URL, genus, author, licence name, licence URL and
  category. The author is the file's Artist field with markup removed; email addresses are removed from author
  fields (the Commons Artist field of `File:Crassula_ovata_+_Florero.jpg` carried one, so its author is given as
  "Arch. Attilio Mileto" only).
- The files were chosen from names, descriptions and categories (the dev has not seen the pixels); the owner
  approved the list as proposed on 2026-12-04.

What would be done with an image: it is downloaded to a git-ignored folder, sent as a photo in a request to the
Anthropic API during a live run (`scripts/run_live_eval.py --approved`), and compared with its genus label. It is
not republished and the repository does not hold it. The notes below are the dev's reading of the pages on
2026-12-03; they are not legal advice.

## Candidates

### 1. Wikimedia Commons, one file at a time (chosen by the owner)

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
  adaptations that are shared, and nothing here is shared. The 33 files were proposed in `manifest.toml`
  and the owner approved them; three were removed after the live run (see "Removed after the live run").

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

## What the owner decided

1. 2026-12-04: Wikimedia Commons, hand-picked; the dev proposed the list and the owner approved all 33 files.
2. Attribution is kept in `manifest.toml` (a private evaluation use); the repository holds no image.

## Removed after the live run

The live identification run on 2026-12-04 (top three contained the true genus for 30 of 33 files) was followed by a
look at the three misses. All three are bad cases, not model errors, so the lead removed them from the manifest:

- `Philodendron_Scandens_Pictus_-_Mickaël_Schauli_-_1.jpg` and `..._-_2.jpg`: the photographs show Scindapsus
  pictus (silver-splashed matte leaves); the Commons category "Philodendron hederaceum" they were listed under is
  wrong. The model answered Scindapsus pictus at 0.80 and 0.82.
- `Starr_080103-1176_Monstera_deliciosa.jpg`: only leaf stalks and stems in a garden-centre tray, no leaf blades;
  the model rightly returned no candidate.

The genus label of a file comes from its Commons category, which can be wrong; the live run found two such files.

## Rules this folder keeps

- An image enters `manifest.toml` only with its file page URL, file URL, expected genus, author, licence name,
  licence URL and category.
- A licence that restricts commercial use or derivatives (any NC or ND variant) does not qualify.
- Nothing is committed here except `LICENCE.md` and `manifest.toml`; downloaded images go to a git-ignored folder.
