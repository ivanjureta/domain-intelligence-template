# DIF domain template

Use this repository to build a domain with the Domain Intelligence Framework (DIF) and publish it as a website. A domain is a connected set of patterns on 1 topic. Concepts, propositions and causal claims state and justify the patterns. Cases test them, and a reasoning tool applies them. [PATTERNS.md](PATTERNS.md) defines each element, and [AGENTS.md](AGENTS.md) gives the procedure an AI agent follows.

## Start a domain

1. Choose **Use this template** on GitHub and create your domain's repository. Keep it private until you decide to publish.
2. Ask your AI agent, in the new repository: "Use DIF for [your topic]." The agent sets the topic, scope and identifier prefix in [patterns.json](patterns.json), then works through the 4 stages in AGENTS.md. It commits on a branch and opens a pull request.
3. The workflow **Check domain** runs the checker on each pull request and shows its result. Review the pull request and merge it when you agree with it.

## Use DIF in Claude Code without this repository

This repository is also a Claude Code plugin that holds the DIF skill. To use DIF in any folder, run this once in Claude Code:

```text
/plugin install domain-intelligence-framework --marketplace ivanjureta/domain-intelligence-template
```

Then ask "Use DIF for [your topic]." To get a newer version, run `claude plugin update domain-intelligence-framework@domain-intelligence` in your shell. [SKILL.md](SKILL.md) is the skill, and `.claude-plugin/` holds the plugin's manifests. Leave them in place: they don't affect your domain.

## Publish the website

The site is built from patterns.json by `python patterns.py site`. Nothing is published until you decide.

1. In [site.json](site.json), set the title, the owner and the terms of use, and set `"publish": true`. The site is not built while the terms are empty.
2. In the repository's **Settings**, open **Pages** and choose **GitHub Actions** as the source.
3. Merge to `main`. The workflow **Publish site** builds the site and deploys it at `https://<owner>.github.io/<repository>/`, or at your custom domain.

With GitHub Free, GitHub Pages works only for public repositories, and a published site is public. See GitHub's documentation on its plans before you publish from a private repository.

## Release a version

A release freezes the domain file under a version number. Released files never change, so others can cite them.

```sh
python patterns.py release patterns.json 0.1.0 --summary "First release"
```

Commit the new `releases/` folder, `releases.lock.json` and `site.json`. The site lists the release, and each item page says whether it has changed since.

## Preview locally

```sh
python -m pip install -r requirements.txt
python patterns.py check patterns.json
python patterns.py site patterns.json
python -m http.server --directory site 8000
```

The site also gives agents a way in: files such as `llms.txt` and `data/index.json`, a skill to download from the page "For agents", and `functions/mcp.js`, an MCP server for hosts that run functions. GitHub Pages runs no server code, so the MCP server is not deployed there.

## Updating DIF

[framework.ref](framework.ref) names the DIF commit these files come from and lists the DIF files. To update, copy those files from the latest version of this template. Your domain files are not among them: patterns.json, site.json, WORK.md, README.md, releases/ and releases.lock.json.
