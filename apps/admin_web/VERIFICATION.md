# PR 22 release checks

Run from apps/admin_web with Node 22.19 or later supported LTS.

    npm ci
    npm run lint
    npm run typecheck
    npm test
    npm audit
    npm run build

Use a disposable marked demo database for tests that write records. Keep production credentials out of local tests. Start FastAPI and the portal on localhost port 3001 as documented. Set DEMO_SEED_PASSWORD privately in the test shell. Install Playwright and Chromium in a separate Python test environment for the browser journey.

    python tests/journey.py
    node --env-file=.env.local --experimental-strip-types tests/expiry.mjs

The browser journey creates synthetic records, checks mobile layout, society isolation, account restrictions, management operations and audit history. The expiry test checks concurrent refresh and expiry using a dedicated test login.

Manual acceptance checks:

1. Run setup twice on disposable data. Confirm the second run retains encrypted sessions and secrets. Verify smp_portal cannot read public.users and the old admins view is gone.
2. Sign in as Amber admin. Confirm only Amber is available. A super admin can switch societies. Remove a test role and verify access is denied on the next request.
3. Stop both servers and docker compose stop db. Start using only start-dev.ps1 and npm run dev. Verify the same credentials work and previously saved records remain. Never remove the volume.
4. Replay a logged-out cookie and expect 401. Check foreign Origin or missing X-Portal gives 403. Verify only an opaque cookie is issued and a staging HTTPS deployment sets Secure, HttpOnly and SameSite=Strict.
5. Test expired refresh, upstream outage and rollback recovery. Confirm failed writes are checked before retrying. Verify daily startup fails on pending migrations without changing the database.
