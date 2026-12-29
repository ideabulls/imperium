# Preview harness (dev-only)

Photographs screens and clicks through the navigation using sample API
answers, so no staging or production data is touched. Nothing here is
imported by the app or included in its build. Uses the Playwright copy
installed on the machine (not an app dependency).

```
cd apps/web
NEXT_PUBLIC_APP_ENV=staging pnpm build
NEXT_PUBLIC_APP_ENV=staging npx next start -p 3100 &
node scripts/preview/check-nav.mjs          # every sidebar link, founder and staff
node scripts/preview/check-phone.mjs /tmp/shots  # install, alerts, offline and sign-in as a phone app
STAGE=2 node scripts/preview/shoot.mjs /tmp/shots   # screens for a stage: desktop, tablet, phone; light and dark
```

Every screenshot carries a "Preview · sample data" tag.
