# Production deployment and rollback

This runbook provisions the pilot on the owner's Cloudflare account. GitHub Pages remains the public fallback. Its URLs and previously public articles are independently accessible, so delay enforcement applies only to the Worker surfaces. Subscription exclusivity requires a deliberate future cutover of any content that is still being published publicly by GitHub Pages.

## Owner authorization

1. Sign in or create a free Cloudflare account in the Cloudflare dashboard. Complete login and verification in Cloudflare. Keep passwords, MFA codes and API tokens out of chat and Git.
2. From a private owner-controlled terminal in this directory, run `npm ci` and `npx wrangler login`. Approve the browser authorization for the intended account. Run `npx wrangler whoami` and confirm the account before creating resources. To delegate, grant access through Cloudflare account membership or use an account-scoped API token stored in the executor's secret manager. Restrict it to this account and the Workers Scripts, D1 and required hostname deployment permissions. Have the owner configure Access separately.
3. Run `npx wrangler d1 create feedsovereign-platform`. Copy `wrangler.toml` to `.wrangler-production.toml` and replace its all-zero database UUID. Add the approved custom hostname on a Cloudflare-managed zone. For example:

   ```toml
   routes = [{ pattern = "feeds.example.com", custom_domain = true }]
   ```

   Put this top-level property before `[triggers]`. Keep `workers_dev` and `preview_urls` disabled. Run `npx wrangler d1 migrations apply DB --remote --config .wrangler-production.toml`.
4. In Zero Trust, create a self-hosted Access application for the hostname with protected paths `/admin*` and `/account/*` in the same application. Allow the owner and intended signed-in users through the identity provider. The Worker separately enforces owner and editor permissions. Keep `/reader`, `/api/articles`, and `/feeds/platform.xml` public. Set the Access issuer, audience and owner's email in the deployment configuration's `[vars]` or using `wrangler secret put`. Deploy with `npx wrangler deploy --config .wrangler-production.toml`.
5. For the Python bridge, generate a dedicated high-entropy secret in a password manager. Use `npx wrangler secret put EDITORIAL_BRIDGE_SECRET --config .wrangler-production.toml` and enter it at Wrangler's private prompt. Save the same value as `FEEDSOVEREIGN_BRIDGE_SECRET` and set `FEEDSOVEREIGN_BRIDGE_URL` to the Worker HTTPS URL ending in `/internal/editorial-snapshot` in the GitHub `github-pages` environment's secrets. The bridge endpoint validates a signed body and timestamp. The existing Python job writes the artifact outside Pages and sends it directly to D1. Existing public feed import continues to carry the Python publication decision and unchanged original URL. The bridge does not publish private evidence or turn an unverified candidate into a verified arrest.
6. Test billing is optional. In Stripe's test environment, create monthly USD prices of 1999 and 499 cents. Put the IDs in `STRIPE_PRO_TEST_PRICE` and `STRIPE_PREMIUM_TEST_PRICE`; use `wrangler secret put STRIPE_TEST_SECRET` for the test API key. The code rejects live keys and live API responses. Use a Stripe test card and verify the return from Checkout under the same Access identity. This pilot grants the current verified test period once; recurring renewals, cancellations and production billing are outside its acceptance.

## Acceptance and operating limits

- Wait for an actual ten-minute scheduled event and inspect the Worker invocation and its CPU usage in the Cloudflare dashboard. Compare with the active plan limits before widening the source list. Confirm D1 source counts and timestamps advance. Recheck the Reader and RSS without a Cloudflare session.
- Verify the owner, an invited editor, and an outsider with real identities. An editor may remove and restore content. The owner alone can manage roles and test subscriptions. The signed-in reader URLs are `/account/reader` and `/account/feed.xml`. Both direct RSS and API responses share the availability gate and are sent without a shared cache. Administrator availability is 30 seconds, Professional 60 seconds, Premium 300 seconds, and Free 900 seconds, measured from initial admission to the Worker.
- Check that the Python build can still publish GitHub Pages if the bridge is down. Verify the private snapshot is present in the admin UI, absent from public responses and absent from exported Pages artifacts. One private snapshot is retained by the Worker; it does not replace the existing evidence store.
- Review Workers and D1 usage. No paid plan, payment method activation, R2 bucket, or live billing is required by the pilot code.

## Backup and rollback

Before applying later migrations, record a D1 Time Travel bookmark and an active Worker deployment version. Export a private backup with `umask 077` and `npx wrangler d1 export DB --remote --config .wrangler-production.toml --output /path/to/private-backup.sql`. Store it encrypted with restricted access. It contains private review and account data. Verify restoration against a separate private test database. Use `npx wrangler rollback VERSION_ID --config .wrangler-production.toml` to return to a compatible Worker. A database restore requires a separate explicit owner decision because it discards later data. To pause the bridge, remove its GitHub environment URL and secret together. GitHub Pages remains the fallback during the pilot.
