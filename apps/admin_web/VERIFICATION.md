# SK-01–03 review notes

Baseline: feat/admin-web-foundation at f0af1aedb96a94c16599ebce4318732977c73ea3 in the supplied ZIP. The default GitHub tree matched that commit at review. The comparison used the backend/app Python sources with normalized line endings. The portal changes have not been pushed.

## Exercised on Linux

- Node 24, production Next server, headless Chromium, Python 3.12, uploaded FastAPI application, isolated PostgreSQL 16.16, migrations through 0ce6915ab2df and synthetic seed. Repeated the Python launch with the same data volume and user home. No Docker Engine or PowerShell session was available in this environment.
- Clean archive installation, TypeScript, ESLint, production build, six validation and lookup tests and npm audit. npm reported zero known findings and an ESLint 9 support warning. Review development toolchain upgrades separately.
- Browser exercised platform sign-in, Amber to Indigo selection, ownership labels, a 390px viewport, a building form submission and audit UI. The rest of the write journey uses authenticated HTTP requests through the production Next server against FastAPI, not automated clicks on every form.
- Platform create, edit, suspend and activate. Create admin, assign membership and role, list, update account, toggle membership and remove role.
- Resident and guard denied. Dual-role account allowed only Amber administration. Amber admin denied Indigo directory and platform listing/creation. Wrong Origin rejected. Logout removes access. One simulated invalid access credential followed by three parallel requests refreshed once. Forced session expiry required sign-in.
- Building, generated floors, flat creation, unit type creation and change, resident creation, vehicle registration/edit/deactivation, ownership creation/edit/transfer, lease creation/edit/end, occupancy conflict, checkout and check-in. Audit action matched the created building ID. Approval API unavailable state tested.

## Before marking complete

1. Test Windows startup after reboot on your original seeded volume. Review the portal schema, role grants, encrypted storage and session approach with Om.
2. Review visual alignment with the approved Figma and run additional keyboard, mobile, tablet and browser tests. No Figma source was supplied in the code archive.
3. Check MB-02 against docs/api/onboarding/README.md on feat/resident-onboarding-approval. Confirm a decision changes the live application state and produces a visible audit event. Until then, leave the flag off.
4. Open a draft pull request to the agreed integration branch. Include only apps/admin_web. Keep any previous .venv-backup or database material out of the commit.
