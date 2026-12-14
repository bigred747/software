# Luxe Mission Score Repair 1.1.0

Upload `dist/Luxe-Mission-Score-Repair-v1.1.0.zip` → Plugins → Upload → Activate.

Never publishes. Never rewrites `amazon.com` or `amzn.to` retail URLs.

## Live score math (Mission Control 1.8.x)

Only verified green / yellow / red rows count. Manual and info are excluded.

Example from 87/100 with 39 green, 1 yellow, 5 red:

`(39 + 0.5×1) / (39+1+5) × 100 ≈ 87`

Clear the 5 reds (keep the yellow) → about **99/100**. Clear the yellow too → **100**.

## The five verified reds this build targets

1. **Amazon affiliate batch evidence** — rendered buyer guides / products still expose `m.media-amazon.com` as `href` (gallery) or inside Pinterest `media=` query values. Real `amazon.com/dp` links already have sponsored/nofollow/tag.
2. **Hard no-publish lock** — needs complete Blog Master companion evidence + hard lock filters.
3. **Settings + Safety Lock automation** — needs `rbsmc_no_publish` / approval-only evidence and Auto Publish off.
4. **Content Audit + Approval automation** — RED while Verified Auto Publish is enabled; this plugin turns known Auto Publish options off.
5. **Dashboard automation** — stays red while any scored red/yellow it summarizes remains; clears when the others clear.

## After activation

1. LiteSpeed → Purge All
2. Open `/` once
3. Open one buyer guide once (so Amazon CDN anchors are repaired in cache)
4. Mission Control → refresh Automatic Dashboard

## Also true on the public site (separate from this score)

* Homepage films load (mp4 200)
* Storefront Repair 1.4.1 late CSS paints shop/category WOW palette after purge
* Guide + Amazon buttons + Watch bars are present
