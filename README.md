# Tile ideas for everyone

This repository (https://github.com/andretheile/tilee-gallery) is the gallery of tile ideas that every Tilee hub follows unless its administrator takes it off (docs/contract.md of the product, section 112). An idea is a tile that someone made on their own board and gives to everyone: its page, its manifest, made-up example data, and a card with a title and a description. Every build of the product carries a copy of this gallery as it stood at a named commit, and a hub that reaches the internet also fetches its published form from time to time. People see the ideas in their hub's gallery, marked as coming from here, and take one onto their board as they take any tile.

Nothing gets in unseen: every idea comes as a proposed change, the product's own check runs on it, and a maintainer reads it before it is merged.

**Where this stands today.** Tilee's own code is not public yet. Until it is, the automatic check and the publishing described below are not switched on, and their workflow files are not in this repository: a maintainer runs the check by hand on every proposal, and hubs get these ideas through the copy that every build carries. You cannot run the check yourself yet either; "What the check refuses" below says what it looks for.

## What an idea is

One folder per idea, named as the idea: lowercase letters, digits and hyphens, at most 40 characters (`packing-list`).

```
<name>/
  idea.json      the card: version, the tile's size, tags, licence, the name you want to be credited by
  index.html     the tile itself: one self-contained page
  widget.json    its manifest: title, description, size, data version
  example.json   made-up data that shows it working; never anybody's own
  refresh.mjs    optional, and only when widget.json names it: a script that fetches the tile's data
  connect.mjs    optional, and only when widget.json names it: a script that connects a service
```

`idea.json`:

```json
{
  "version": 1,
  "size": { "w": 4, "h": 4 },
  "tags": ["packing", "travel"],
  "credit": "Ann Gardner",
  "licence": "Apache-2.0",
  "en": { "title": "Packing list", "description": "A list you reuse for every trip." },
  "de": { "title": "Packliste", "description": "Eine Liste für jede Reise." }
}
```

- `version` starts at 1. Raise it whenever you change any file of the idea: hubs replace the version they have with a higher one, never with a lower one.
- `size` is the tile's size in grid units, the same as `size` in `widget.json`.
- `credit` is the name you want to be credited by, as you type it, or left out for none. It is never a handle, a mail address or the address of a site; the product adds no name of its own.
- `licence` is `Apache-2.0`: the gallery takes nothing else.
- `en` is required; `de` is wanted, so that German pages show the card in German. Titles have at most 80 characters, descriptions at most 500.
- `index.json` is not part of an idea and is never committed here: it is made when the gallery is published.

## What the check refuses

The check is the product's own code, the same that a hub runs before it lists an idea, so what passes here is listed everywhere and what a hub would leave out fails here. It reads and parses the files and never runs anything of them. It refuses:

- a file that is not one of those above, a folder or a link inside an idea, a file over 256 KB, an idea's files over 512 KB together;
- a page that breaks the product's rules for a tile's page: it loads nothing (no `fetch`, no connection of any kind), keeps nothing in the browser, loads scripts only from `cdn.jsdelivr.net` and `cdnjs.cloudflare.com`, has every picture, font and style inline, and never navigates its own frame;
- a script loaded from a CDN without an exact version (`…/npm/chart.js@4.4.1/…`; from GitHub a full commit; never a range, `latest` or a branch) or without its hash, `integrity="sha384-…"` (or SHA-512) with `crossorigin="anonymous"`, and a module a script imports from elsewhere. So what was checked is what runs: the browser refuses a file whose hash is not the one written. The value is the file's SHA-384 in base64: `curl -fsSL <address> | openssl dgst -sha384 -binary | openssl base64 -A`;
- an idea that cannot be judged within the work a judgment may take (the same budget in this check and in every hub);
- a `widget.json` the hub would not take as it is, one that declares queries, jobs, an embed, a site or a project, a script it does not name, or a `from` (a take writes that);
- an email address, and anything that looks like a key or a token, in any file, `idea.json` included;
- an `idea.json` that is not as above, a title or description with control characters or characters that change the direction of text, and a licence other than Apache-2.0.

## Checking your idea yourself

With a checkout of the product (the version the workflow in `.github/workflows/check.yml` names) and Node 24:

```sh
cd <the product>
pnpm install
pnpm gallery:check --dir <your checkout of this repository>
```

It prints each fault with its file and line, and `no faults` when there are none.

## Proposing an idea

1. Make the folder. From a Tilee hub: offer your tile to your hub's library first, then press "Share with everyone" on its card in the gallery. The page makes the folder from your offer exactly as the library holds it, shows it file by file, and gives it to you as one download (`<name>.zip`, holding `<name>/…`). The hub sends nothing anywhere for it.
2. With your own account here, fork this repository, add the folder at its top, and open a pull request. Change nothing else: a proposal that touches anything but idea folders is for a maintainer to make.
3. The check runs on your pull request. A maintainer reads the idea, the page and every script, and merges it or tells you what to change.

## The licence, and what cannot be taken back

Every idea here is under the Apache License, Version 2.0 (`LICENSE`): anyone may copy, change and pass it on. Once the gallery has taken your idea, copies of it are in other people's hubs and in builds of the product, and on their boards; it cannot be taken back. It can only be left out of later versions of the gallery: propose its removal like any other change.

## For maintainers

- **Publishing.** `.github/workflows/publish.yml` runs on every push to `main`: it checks every idea with the product at its named version, writes the ideas and a fresh `index.json` into a folder of static files and publishes it. Its address is what a hub's `PRODUCT_GALLERY_URL` names.
- **The product's copy.** Before a release, a maintainer of the product renews the copy it carries, in one step, from a clean checkout of this repository: `pnpm gallery:pull <checkout>` checks it, replaces `gallery/shared` and writes `index.json` and `source.json` (this repository's address and the commit). Then commit that in the product.
- **Raising the product's version** in both workflows (`PRODUCT_REF`) is how a new check comes here; do it together with the product's release, so that the check and the hubs that fetch judge alike.
- **Before the workflows go in.** On `pull_request`, GitHub runs the workflow files of the proposal itself, so a proposal could change the check that judges it. Set this up on GitHub first:
  - a ruleset for `main` that requires a pull request, the review of the code owners (`.github/CODEOWNERS` names who owns `.github/` and this README), and the status check of `check.yml`;
  - the check as a required workflow taken from the default branch (a ruleset's "Require workflows to pass before merging", with `.github/workflows/check.yml` at `main`), so that the copy of the check that runs is the one already on `main`, whatever a proposal changes;
  - GitHub Pages with "GitHub Actions" as its source, for `publish.yml`.
  The workflows are prepared and untested; `PRODUCT_REPOSITORY` and `PRODUCT_REF` are placeholders until the product's repository is public, and each action's pinned commit is to be checked against its tag.
