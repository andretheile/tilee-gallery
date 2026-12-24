# Tile ideas for everyone

This repository (https://github.com/andretheile/tilee-gallery) is the gallery of tile ideas that every Tilee hub follows unless its administrator takes it off. An idea is a tile that someone made on their own board and gives to everyone: its page, its manifest, made-up example data, a card with a title and a description, and its scripts when it has any. A tile that runs Python packages names a project of the gallery, kept beside the tiles in `projects/`. Every build of the product carries a copy of this gallery as it stood at a named commit, and a hub that reaches the internet also fetches its published form from time to time. People see the ideas in their hub's gallery, marked as coming from here, and take one onto their board as they take any tile.

Nothing gets in unseen: every idea comes as a proposed change, the product's own check runs on it, and a maintainer reads it before it is merged.

## What is where

```
tiles/           the ideas, one folder each, and nothing else
  <name>/
games/           the ideas that are games, one folder each, and nothing else
  <name>/
projects/        the projects of packages the ideas name, one folder each, and nothing else
  <name>/
README.md        this guide
LICENSE          the licence of every idea
.github/         the owners file, the pull request's template, the check and the publishing
```

Everything but `tiles/` and `games/` is the maintainers'; a proposal may add or change a folder in `projects/`, but only with the code owners' review (`.github/CODEOWNERS`). An idea lives in `tiles/<name>/`, a game in `games/<name>/`, and nowhere else, a project in `projects/<name>/`; the check fails a folder or a file at the top that is not one of those above.

## What an idea is

One folder per idea in `tiles/`, or in `games/` for a game, named as the idea; a name is one idea's in both together, since the published gallery has the games in `tiles/` with the others. A name is lowercase letters, digits and hyphens, at most 40 characters (`tiles/packing-list/`).

```
tiles/<name>/
  idea.json      the card: version, the tile's size, tags, licence, the name you want to be credited by
  index.html     the tile itself: one self-contained page
  widget.json    its manifest: title, description, size, data version
  example.json   made-up data that shows it working; never anybody's own
  refresh.*      optional, and only when widget.json names it: a script that fetches the tile's data
  connect.*      optional, and only when widget.json names it: a script that connects a service
  job.*          optional, and only for a tile that names a project: the one script every job of it runs
```

A script is in Node (`.mjs`) or Python (`.py`), as a workspace runs it. `widget.json` may have set-up steps, as a hub's own library takes them. A tile that names a project in `widget.json` (`"project": "<name>"`) may also have jobs: each runs `job.*` with its own arguments, and may ask the person one thing when it is started.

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
- `index.json` is not part of an idea and is never committed here: it is made when the gallery is published, and names every file by its path, `tiles/<name>/<file>` and `projects/<name>/<file>`.

## What a project is

A project of packages is the Python packages a tile's scripts and jobs import, from PyPI, at exact versions and with their hashes, and the hosts they may reach. One folder per project in `projects/`, named as the project: a lowercase letter, then lowercase letters, digits and underscores, at most 32 characters (`projects/example_sync/`). Every tile that names it uses the same project; a hub sets it up in a workspace once, when the person who takes such a tile says yes to it.

```
projects/<name>/
  project.json   version, the main package, the hosts, what it is for
  lock.txt       every package, the main one among them, as `name==version --hash=sha256:…`
```

`project.json`:

```json
{
  "version": 1,
  "package": "example-sync",
  "hosts": ["api.example.org", "*.cdn.example.org"],
  "purpose": { "en": "Fetches your runs from the service.", "de": "Holt deine Läufe vom Dienst." }
}
```

- `version` starts at 1 and is raised with any change of either file. Hubs replace the version they have with a higher one, never with a lower one, and every tile that names the project gets the new one.
- `package` is the main package; the lock must name it.
- `hosts` are the names its code may reach from a workspace, at most 20 (an empty list for none): public names, each as `api.example.org` or `*.example.org`; no address, port, path, `localhost` or a name of a private network.
- `purpose` says in one or two sentences what the project is for: `en` is required, `de` wanted, at most 300 characters each. A person reads it before they say yes.
- `lock.txt` is a workspace's lock: one package per line, `name==version` and at least one `--hash=sha256:…`, every package the main one needs, at most 300 lines and 192 KB. Make it with `pip-compile --generate-hashes` or `uv pip compile --generate-hashes`.

A project from a repository, a tile with queries, an embed and a site are not taken here: a project from a repository is code that is not on PyPI at a version and hash anyone can check, and the others need the data or the address of a person's own board.

## What the check refuses

The check is the product's own code, the same that a hub runs before it lists an idea, so what passes here is listed everywhere and what a hub would leave out fails here. It reads and parses the files and never runs anything of them. It refuses:

- a folder or a file at the top that is not one of those above, anything in `tiles/` or `games/` that is not an idea's folder, a name that is in both, and anything in `projects/` that is not a project's folder;
- a file that is not one of those above, a folder or a link inside an idea, a file over 256 KB, an idea's files over 512 KB together;
- a page that breaks the product's rules for a tile's page: it loads nothing (no `fetch`, no connection of any kind), keeps nothing in the browser, loads scripts only from `cdn.jsdelivr.net` and `cdnjs.cloudflare.com`, has every picture, font and style inline, and never navigates its own frame;
- a script loaded from a CDN without an exact version (`…/npm/chart.js@4.4.1/…`; from GitHub a full commit; never a range, `latest` or a branch) or without its hash, `integrity="sha384-…"` (or SHA-512) with `crossorigin="anonymous"`, and a module a script imports from elsewhere. So what was checked is what runs: the browser refuses a file whose hash is not the one written. The value is the file's SHA-384 in base64: `curl -fsSL <address> | openssl dgst -sha384 -binary | openssl base64 -A`;
- an idea that cannot be judged within the work a judgment may take (the same budget in this check and in every hub);
- a `widget.json` the hub would not take as it is, one that declares queries, an embed or a site, jobs without a project, a script it does not name, or a `from` (a take writes that);
- a tile that names a project the gallery does not have in `projects/`, or one that fails, and a project no tile names;
- a project's folder with another file than `project.json` and `lock.txt`, a `project.json` that is not as above, and a `lock.txt` a workspace would not take: a line that is not `name==version` with its hashes, a package twice, an option, a link or an address, the main package missing, more lines or bytes than allowed;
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

The check cannot know what a package does. It knows the lock's form, that the main package is in it and that the hosts are public names; it never downloads a package. Whether the packages at those versions are the ones they claim to be, and whether the code reaches only those hosts, is for a maintainer to look at (below), and a workspace holds its code to the hosts when it runs.

## Proposing an idea

One tile per pull request, and nothing outside its folder `tiles/<name>/` (`games/<name>/` for a game) but, for a tile that names a project, that project's folder `projects/<name>/`: a new idea, or a new version of one with a higher `version`. A tile that runs a project of your workspace takes it along when the gallery does not have it with that lock and those hosts: as a new project, or as a new version of the gallery's, which every tile that names it then gets. When the gallery has it as it is, only the tile goes. Offer your tile to your hub's library first, then press "Share with everyone" on its card in the gallery: the page makes the folder from your offer exactly as the library holds it and shows it file by file. What comes next depends on the hub.

**From a Tilee hub with a gallery App** (its administrator set one up; the page then says "Propose it"):

1. Press "Propose it". The hub keeps the folder exactly as you saw it; nothing leaves the hub yet. Its card says where your proposal stands, and you can take it back while it waits.
2. The hub's administrator looks at it, with its preview and its files, and sends it here, or declines it with a sentence for you. A send judges it again with the gallery's rules of that moment and makes one branch, one commit and one pull request for it, by the hub's App (`<its name>[bot]`), with exactly the folder at `tiles/<name>/`, the project's at `projects/<name>/` when it goes along, and nothing else. The pull request says whether it adds or changes a project, from which version to which, and which other tiles name it; what the project is for is in its files only. Its text says "Proposed by <your handle> on <the hub's host>", the handle as plain text; your consent said so.
3. The check runs on the pull request, and a maintainer reads the idea, the page and every script, and merges it or closes it. Your card shows the link, and whether it was merged or not taken.

**From another hub, or by hand:**

1. Make the folder: on a hub without an App, the page gives it to you as one download (`<name>.zip`, holding `tiles/<name>/…` and, when it goes along, `projects/<name>/…`, so that it unpacks at the top of a checkout); by hand, make the folders as above.
2. With your own account here, fork this repository, put the folders in `tiles/` and `projects/`, and open a pull request. Its template says what you agree to.
3. The check runs on your pull request. A maintainer reads the idea, the page, every script and the project, and merges it or tells you what to change.

## The licence, and what cannot be taken back

Every idea here is under the Apache License, Version 2.0 (`LICENSE`): anyone may copy, change and pass it on. Once the gallery has taken your idea, copies of it are in other people's hubs and in builds of the product, and on their boards; it cannot be taken back. It can only be left out of later versions of the gallery: propose its removal like any other change.

## For maintainers

- **Merging a project.** A project runs in the workspace of everyone who takes a tile that names it. Merging one, or a new version of one, is vouching for packages at exact versions and hashes that nobody here can read line by line, and nobody at a hub either: the check knows only the lock's form, and a hub shows the person what the files say. What limits the damage is the fence a workspace puts around a project (its own user, only the hosts agreed to, wheels only, so that no package's code runs while it is installed), the person's yes to exactly the lock and hosts the hub checked, and the hashes, so that what was merged is what is installed. Before you merge, look at:
  - the main package: its source and its maintainers, on PyPI and where its code lives, how long it has been published, and whether the purpose says what it does;
  - its contract file, when it ships one (`<package>/contract.toml` in its wheel), for the hosts and secrets it names;
  - the hosts: each one the purpose or the contract explains, and no wildcard wider than the service needs;
  - the lock: that every version exists on PyPI as a wheel with exactly these hashes (`pip download --only-binary=:all: --no-deps --require-hashes -r lock.txt` in a throwaway folder tells, without running anything of them), and that every package in it is one the main one needs (a package nobody needs, or a name one letter away from a known one, is a reason to ask);
  - for a new version: what changed against the version before, and the other tiles that name it, which the pull request lists; they get the new version too.
  When in doubt, ask in the pull request, or close it.
- **A tile that names a project is code of that project.** In a workspace that has the project, the tile's scripts and jobs run as the project's user, with its files, its tables and its hosts, beside every other tile that names it, whoever made them. So read the scripts of such a tile as you read the project's own code, also when the project itself does not change and whoever proposes it is not who proposed the project. The check prints a notice on every pull request that changes such a tile, and a pull request from a hub says so too.
- **Publishing.** `.github/workflows/publish.yml` runs on every push to `main`: it checks every idea and project with the product at its named version, writes `tiles/`, `projects/` and a fresh `index.json` into a folder of static files and publishes it. Its address is what a hub's `PRODUCT_GALLERY_URL` names.
- **The product's copy.** Before a release, a maintainer of the product renews the copy it carries, in one step, from a clean checkout of this repository: `pnpm gallery:pull <checkout>` checks it, replaces `gallery/shared/tiles` and `gallery/shared/projects` and writes `index.json` and `source.json` (this repository's address and the commit). Then commit that in the product.
- **Raising the product's version** in both workflows (`PRODUCT_REF`) is how a new check comes here; do it together with the product's release, so that the check and the hubs that fetch judge alike.
- **Rules for `main`.** On `pull_request`, GitHub runs the workflow files of the proposal itself, so a proposal could change the check that judges it. Until rules enforce it, a maintainer looks at whether a proposal touches anything outside its one folder before merging, and `publish.yml` checks everything again with the workflow on `main` before anything is published. What enforces it on GitHub:
  - a ruleset for `main` that requires a pull request with one approval, the review of the code owners (`.github/CODEOWNERS`: everything but `tiles/` and `games/`, `projects/` included and a new file at the top too), and the status check of `check.yml`;
  - the check as a required workflow taken from the default branch (a ruleset's "Require workflows to pass before merging", with `.github/workflows/check.yml` at `main`), so that the copy of the check that runs is the one already on `main`, whatever a proposal changes;
  - GitHub Pages with "GitHub Actions" as its source, for `publish.yml`.
  A required approval also stops a hub's merge of a proposal it sent, unless its App is allowed to bypass the rule.
