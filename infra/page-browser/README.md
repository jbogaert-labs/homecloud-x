# Page browser (plugin Website changes)

English · [Nederlands](README.nl.md)

Opens web pages that only show their content with JavaScript, for the plugin Website changes. It
runs Chromium in a container of its own, next to the platform or on another machine (amd64 and
arm64). Without it, everything else of the plugin keeps working.

```bash
cp .env.example .env            # fill in PAGE_BROWSER_TOKEN
docker compose up -d --build
```

Then in the platform: Admin → Plugins → Website changes, with the address
`http://<this machine>:8650` and the same token. The choice "Open in a browser" then appears in the
form of a website.

- Every page gets a new browser without history or cookies, in a process with a time limit of 75
  seconds. The container keeps nothing.
- The browser reaches the internet only through a proxy that refuses your own network, except for
  an administrator who turned off "Internet addresses only".
- Do not forward the port to the internet.
- The log says "Chromium runs without its own sandbox" when the host does not allow user
  namespaces, for example in some LXC containers. It works, with one layer of protection less. On
  Ubuntu 24.04, `sysctl kernel.apparmor_restrict_unprivileged_userns=0` allows them.
- `seccomp.json` comes from [Playwright](https://github.com/microsoft/playwright) (Apache-2.0):
  Docker's default profile plus user namespaces.

More: [docs/websites.md](../../docs/websites.md).
