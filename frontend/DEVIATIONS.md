# Frontend deviations and notes

Everything here is where the app differs from, or had to interpret, `docs/CONTRACTS.md`.

## Contract gaps the app had to assume
- **Home `note` keys.** The contract only says `note:{key,params}`. The app renders these keys through
  l10n (anything else is hidden): `rover_idle`, `no_data_today`, `soil_dry{value}`, `soil_saturated{value}`,
  `humidity_high{value}`, `gas_elevated{sensor,value}`, `heat{value}`, `all_good`, `session_running`.
  The backend should emit exactly these keys (or tell the app about new ones).
- **Band keys.** `tiles[].band.key` is localized for: `cold cool comfortable hot very_hot very_dry_air moderate
  humid very_humid dry adequate moist saturated baseline elevated high` (spaces/hyphens are normalised to `_`).
- **Admin lists.** `GET /admin/requests|users|devices` are read as a bare JSON list or `{items:[...]}`.
  Device rows read `id`/`device_id`, `name`, `farm_id`, `last_seen`, `owner_name`/`owner`. User rows read
  `id,name,username,phone,status`.
- **`GET /chat/sessions/{id}`** is read as `{messages:[...]}` or a bare list; assistant rows use `content`,
  `display`, `meta`.
- **`/chat/stream` `final` frame** may be the bare agent response or `{response:{...}, session_id, message_id}`.
  A plain-JSON reply (no `text/event-stream` content type) is converted into one final event.
- **Diagnosis `result`** is the Agent B response (`display`, `visual`, `environment`, `research`).
- **Reset flow** calls `/auth/complete` with the placeholder username `reset_user` (the contract says the username is
  ignored for `reset`, and this keeps schema validation happy).
- **Phone numbers** are normalised to E.164 on the device; a bare 10-digit number gets `+91`.
- **Rover control** (`control: {available, via}` from `GET /rover/status`) routes `POST /api/v1/rover/drive|stop|config`
  and `GET /api/v1/rover/state` through the authenticated Backend proxy using the farmer's JWT Bearer token; Flutter
  never holds or sends `X-Control-Key` or `X-Device-Key`. Cleartext HTTP for local LAN testing (`http://<LAN_IP>:8000`)
  is enabled in `android/app/src/debug/AndroidManifest.xml` only, preserving strict HTTPS defaults in release builds.

## Choices
- **Tokens** use `flutter_secure_storage` (falls back to "session not remembered" if storage is unavailable).
  The admin token is only ever in memory.
- **Digits** stay ASCII; `formatNumber` in `lib/core/format.dart` is the seam for native digits later.
- **No Android toolchain here** (`JAVA_HOME` points at a missing `E:\java`), so `flutter build apk` and any
  on-device behaviour were NOT verified: the real SMS app launch, haptics/sound, camera/gallery, secure
  storage and cleartext networking are untested outside unit/widget tests.
- **Translations** (hi, mr, ta, kn) were written by a model, not a native speaker. Agricultural terms
  (band labels, sensor names, badges) in particular need native-speaker review before a real demo.
- **Obstacle haptics**: the red tier fires `HapticFeedback.heavyImpact()` and a short system alert sound once per
  rise into the red tier (not on every reading).
- **Joystick** claims its touch with a custom immediate-accept recognizer so the page behind it never scrolls.
- **Version pins** use fl_chart 0.69.x; it compiled and rendered in widget tests, but chart look and feel was
  not checked on a device.
