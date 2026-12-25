# Smoke tests

A small project per framework, each installing the packages the way a user does:
packed, from outside of this directory. `npm run test:smoke` copies them to a
temporary directory, builds them, and opens them in Chrome.

They show [`../testing/site`](../testing/site), which `prerender.py` made from
[`../testing/package`](../testing/package). The product the Next.js one
configures is [`../testing/shop`](../testing/shop), made by `configurator.py`.
