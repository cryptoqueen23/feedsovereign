# FeedSovereign platform pilot

The Worker collects allowlisted sources on a ten-minute Cloudflare cron and stores articles, source status, editorial decisions, administrator roles and activity in D1. It exposes the public projection at `/feeds/platform.xml` and the Access-protected mobile application at `/admin`. The existing GitHub Pages reader, feeds and article URLs remain in production. The pilot does not route or update those endpoints.

## Source policy

- The existing FeedSovereign regional publication seeds the pilot feed using its public IDs and links. A successful import hides records no longer in that source's published feed. A temporary failure retains the last successful projection, and deliberate suppressions survive recollection.
- Hays Sheriff RSS and the official Round Rock Police newsroom use reusable adapters and enter private review. Only separately written, reviewed general notices can be published through this queue. It does not approve arrest identities or photographs.
- The existing Python PDF, adulthood verification, and booking-photo pipeline continues to own arrest publication. The Worker has no new authorization to retrieve booking data. The remaining migration needs a private bridge for normalized arrest evidence and authorized image references. CAPTCHA, authentication, and provider-restricted portals are outside that bridge's scope.
- Source URLs and adapter selectors are reviewed in version control. The admin UI can pause or resume each source and request collection. It cannot enter arbitrary URLs.

## Cloudflare account setup

1. Create a D1 database on the owner's account and replace the zero UUID in the deployment configuration with its ID. Use `wrangler d1 migrations apply DB --remote` after checking that the binding points to the pilot database.
2. Bind a dedicated custom hostname in the owner's Cloudflare zone. Configure a Cloudflare Access self-hosted app for that hostname's `/admin*` paths only. Require the owner's identity provider and authorized users. Keep the public RSS route outside the Access policy and leave the `workers.dev` and preview URLs disabled.
3. Set `ACCESS_ISSUER` to the team's exact `https://TEAM.cloudflareaccess.com` origin, `ACCESS_AUDIENCE` to the Access application's AUD, and `OWNER_EMAIL` to the owner's provider-verified email. The Worker verifies the signed JWT and checks a second, D1-backed role allowlist. To grant an editor access, include them in the Access policy and in the owner's in-app administrator list.
4. Deploy and verify a real cron event, valid Access login, rejection of anonymous and removed users, the public RSS output, and read/write consistency. The GitHub Pages links should stay in production until the pilot passes these checks. Decisions in the pilot apply to the pilot feed.

## Cost and operations

The pilot uses Workers and D1. Cloudflare lists 100,000 requests/day and 10 ms CPU per Free Worker invocation, and 5 million D1 rows read/day, 100,000 written/day, and 5 GB total storage on Free. Ten-minute collection means 144 cron invocations per day for this Worker. Row and request caps are separate from the CPU cap. Measure real per-source CPU and account-wide limits before enabling larger HTML or PDF sources, especially when scaling to more counties. The local simulator does not establish production limit compliance. [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/) · [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) · [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/)

Cloudflare Access offers a free tier for small teams. Confirm the selected plan, user count and commercial terms on the owner's account before rollout. R2 is unnecessary for this text-only pilot. Its Standard storage tier lists 10 GB-month, one million Class A operations, and ten million Class B operations included each month. A later photo store needs separate asset authorization, private bucket defaults, and cost approval before enablement. The pilot adds no recurring charges today because no remote infrastructure is provisioned. [Access pricing](https://www.cloudflare.com/plans/zero-trust-services/) · [R2 pricing](https://developers.cloudflare.com/r2/pricing/)

## Local checks

Use Node 24. Run `npm ci`, `npm test`, and `npm run check`. Apply D1 migrations with `wrangler d1 migrations apply DB --local`. Start a local Worker with `wrangler dev --local --test-scheduled`. Invoke `/__scheduled` in the local simulator and check `/feeds/platform.xml`. A deployed Access identity is needed for production administrator sign-in. The default local setup rejects administrator requests.
