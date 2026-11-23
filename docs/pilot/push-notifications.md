# Background push notifications

The customer Android/iOS app receives Firebase Cloud Messaging notification payloads while backgrounded or normally closed. The backend keeps the full notification in the inbox and uses a durable per-device queue for push delivery. Provider acceptance is recorded separately from device display. Web push is not implemented.

Categories are `offers`, `greetings`, and `transactional`. Android channels are `quickbuddy_offers`, `quickbuddy_greetings`, and `quickbuddy_transactional`. Transactional messages use high priority; marketing and greetings use normal priority. On iOS, category and thread identifiers preserve grouping. Tapping a notification opens the corresponding inbox category, including a cold launch.

## Connect the Firebase project

1. Register Android package `com.quickbuddy.customer_app` and Apple bundle `com.quickbuddy.customerApp` in the same Firebase project. Download the real client configuration files. Place Android `google-services.json` in `apps/customer_app/android/app/`; place Apple `GoogleService-Info.plist` in `apps/customer_app/ios/Runner/`. The Gradle plugin and Xcode copy phase consume these files. Both paths are ignored by Git. Never place a service-account private key in the mobile app.
2. Enable Firebase Cloud Messaging HTTP v1 for that project. Create a server service account with the Firebase Cloud Messaging API Admin role (or an equivalent least-privilege role). Store its JSON outside source control, for example `.secrets/firebase-push-service-account.json`.
3. Set `FIREBASE_PROJECT_ID`, `FIREBASE_SERVICE_ACCOUNT_PATH`, and `PUSH_TOKEN_ENCRYPTION_KEY` in both API and worker environments. Generate the encryption key with `cryptography.fernet.Fernet.generate_key()` and store it in the deployment secret store. Preserve this key across restarts; changing it invalidates stored token encryption. Set `PUSH_ENABLED=true` only with the real configuration. Restart the API and worker. Run the guarded local migration runner or your deployment migration job first.
4. For iOS, enable Push Notifications for the Apple app identifier and signing profile, and upload an APNs authentication key to Firebase Project Settings > Cloud Messaging. Debug builds use the development APNs entitlement; Release/Profile use production. iOS builds and signing must be verified on macOS.
5. Build and install the newly configured app. Sign in and allow notifications, or use Notifications > Enable notifications. Android 13+ and iOS require user permission. The app registers the messaging target with the authenticated API and updates it on refresh. Sign-out unregisters the provider target and disables the backend installation.

The existing ARQ worker (`backend.workers.main.WorkerSettings`) now runs notification ingestion and push dispatch every five seconds. The standalone database worker supports the same push queue. Neither requires a customer app to remain open. Do not rely on running the API alone.

## API and delivery behavior

- `PUT /api/v1/push/devices`: authenticated installation UUID, messaging target, and `android`/`ios` platform. Targets are encrypted at rest and not returned to callers.
- `DELETE /api/v1/push/devices/{installation_id}`: disables only the caller's registration for that installation.
- `GET /api/v1/push/status`: reports whether server push is configured; it is not a delivery probe.
- `POST /api/v1/admin/customers/{customer_id}/notifications`: platform administrators create an offer, greeting, or transactional notification. Existing order events generate transactional messages automatically. Account creation creates an inbox greeting. Messages created before a device first registers remain in the inbox but are not replayed as push.

Queue claims are committed before provider I/O, have reclaimable leases, retry transient failures up to five attempts, and disable unregistered targets. Per-notification/per-device uniqueness prevents ordinary duplicates; crash recovery is at least once. Android notification tags and APNs collapse identifiers reduce duplicate displays after ambiguous provider responses. Read notifications, disabled registrations, registrations reassigned to another account, and messages older than one day are skipped. Notification text is trimmed for the provider payload; the full text remains in the inbox.

## Required device acceptance test

After configuring real credentials, test each category on a real Android phone and a signed iPhone with the app foregrounded, backgrounded, and normally closed. Verify the visible banner, Android category channel/iOS grouping, cold-launch category navigation, read state, token refresh, and no notifications after logout. Capture provider acceptance and device display separately. This repository's transport and PostgreSQL tests use synthetic targets and do not establish real-device delivery.

Operating systems control notification delivery: Android force-stop requires reopening the app; notification permissions, disabled category channels, offline devices, battery restrictions and APNs policies can suppress or delay messages. A background notification payload is used instead of relying on application polling or a data-only background task.

Provider references: https://firebase.google.com/docs/cloud-messaging/flutter/receive-messages and https://firebase.google.com/docs/cloud-messaging/send/v1-api.
