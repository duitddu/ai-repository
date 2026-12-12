---
name: firebase-mobile-essentials
description: >-
  Mobile Firebase essentials tailored for Android (Kotlin), iOS (Swift), and
  Cloudflare Workers backends: FCM push registration & zero-dependency Web
  Crypto FCM HTTP v1 sending from Workers, cross-platform Firebase Analytics
  event schemas, and dev/release environment separation. Use official `firebase`
  plugin skills for Crashlytics, Remote Config, Auth, Firestore, and Xcode SPM setup.
metadata:
  author: a20
  last-updated: '2026-12-12'
---

# Firebase Mobile Essentials (Android + iOS + Cloudflare Workers)

## Scope & Delegation to Official `firebase` Plugin

Use the installed official **`firebase`** plugin first for standard Firebase setup:
- **Crashlytics**: `firebase-crashlytics`
- **Remote Config**: `firebase-remote-config-basics`
- **CLI / Project / Config Downloads**: `firebase-basics`
- **Firebase Auth / Firestore**: `firebase-auth-basics`, `firebase-firestore`
- **iOS SPM Integration**: `xcode-project-setup`

Use **this skill** for the mobile + Cloudflare Workers patterns not covered by the official plugin.

---

## 1. FCM Push Notifications (Android + iOS + Cloudflare Workers)

### Architecture
- **Mobile clients** obtain the FCM registration token and upsert it to your Cloudflare Workers + D1 `device_tokens(id, user_id, platform, token, app_version, updated_at)` table on sign-in and `onNewToken` / `didReceiveRegistrationToken`.
- **Cloudflare Workers** NEVER install `firebase-admin` (it pulls in Node/gRPC/googleapis dependencies that blow past the `< 250 KB` cold-start budget). Instead, mint a Google OAuth2 access token using Web Crypto (`RS256` JWT) and call the **FCM HTTP v1 API** directly.

### Android Checklist
1. Add `com.google.firebase:firebase-messaging` via `libs.versions.toml` + Firebase BoM.
2. Request `Manifest.permission.POST_NOTIFICATIONS` on Android 13+ (API 33+) at an appropriate user-intent moment, not cold launch.
3. Create explicit `NotificationChannel`s at app startup (API 26+).
4. Subclass `FirebaseMessagingService`:
   - Override `onNewToken(token)` → enqueue authenticated sync to Workers `POST /v1/devices/push-token`.
   - Override `onMessageReceived(message)` → render notification using channel ID + deep link `PendingIntent`.

### iOS Checklist
1. Upload the Apple APNs `.p8` Auth Key (Key ID + Team ID) in **Firebase Console → Project Settings → Cloud Messaging**.
2. Enable **Push Notifications** and **Background Modes → Remote notifications** capabilities in Xcode.
3. Set `UNUserNotificationCenter.current().delegate` and `Messaging.messaging().delegate` at app launch; forward APNs device token to `Messaging.messaging().apnsToken = deviceToken`.
4. Implement `messaging(_:didReceiveRegistrationToken:)` to upsert the FCM token to Cloudflare Workers.

### Cloudflare Workers FCM HTTP v1 Sender (`0` External Dependencies)
Store the service account `client_email`, `private_key` (PKCS#8 PEM), and `project_id` as **Wrangler Secrets** (`wrangler secret put`). Cache the OAuth2 access token at module scope until `expiresAt - 60s`.

```typescript
const GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token";
const FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging";

let cachedToken: { token: string; expiresAtMs: number } | null = null;

function base64UrlEncode(input: ArrayBuffer | Uint8Array | string): string {
  const bytes =
    typeof input === "string"
      ? new TextEncoder().encode(input)
      : input instanceof Uint8Array
        ? input
        : new Uint8Array(input);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function pemToArrayBuffer(pem: string): ArrayBuffer {
  const body = pem
    .replace(/-----BEGIN PRIVATE KEY-----/g, "")
    .replace(/-----END PRIVATE KEY-----/g, "")
    .replace(/\s+/g, "");
  const binary = atob(body);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

async function getFcmAccessToken(clientEmail: string, privateKeyPem: string): Promise<string> {
  const nowMs = Date.now();
  if (cachedToken && cachedToken.expiresAtMs - 60_000 > nowMs) {
    return cachedToken.token;
  }

  const iat = Math.floor(nowMs / 1000);
  const exp = iat + 3600;
  const header = base64UrlEncode(JSON.stringify({ alg: "RS256", typ: "JWT" }));
  const claim = base64UrlEncode(
    JSON.stringify({ iss: clientEmail, scope: FCM_SCOPE, aud: GOOGLE_TOKEN_URL, iat, exp })
  );
  const unsignedJwt = `${header}.${claim}`;

  const cryptoKey = await crypto.subtle.importKey(
    "pkcs8",
    pemToArrayBuffer(privateKeyPem),
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const signature = await crypto.subtle.sign(
    "RSASSA-PKCS1-v1_5",
    cryptoKey,
    new TextEncoder().encode(unsignedJwt)
  );
  const assertion = `${unsignedJwt}.${base64UrlEncode(signature)}`;

  const res = await fetch(GOOGLE_TOKEN_URL, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "urn:ietf:params:oauth:grant-type:jwt-bearer",
      assertion,
    }),
  });
  if (!res.ok) {
    throw new Error(`Google OAuth token exchange failed: ${res.status}`);
  }
  const data = (await res.json()) as { access_token: string; expires_in: number };
  cachedToken = { token: data.access_token, expiresAtMs: nowMs + data.expires_in * 1000 };
  return cachedToken.token;
}

export async function sendFcmPush(params: {
  projectId: string;
  clientEmail: string;
  privateKeyPem: string;
  deviceToken: string;
  title: string;
  body: string;
  data?: Record<string, string>;
}): Promise<{ ok: boolean; unregistered?: boolean }> {
  const accessToken = await getFcmAccessToken(params.clientEmail, params.privateKeyPem);
  const res = await fetch(
    `https://fcm.googleapis.com/v1/projects/${params.projectId}/messages:send`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        message: {
          token: params.deviceToken,
          notification: { title: params.title, body: params.body },
          data: params.data,
        },
      }),
    }
  );

  if (res.ok) return { ok: true };
  const errBody = await res.text();
  const unregistered =
    res.status === 404 || errBody.includes("UNREGISTERED") || errBody.includes("INVALID_ARGUMENT");
  return { ok: false, unregistered };
}
```

> **Token Hygiene**: When `unregistered === true`, delete that `device_token` row from D1 immediately so future fan-outs stay fast and clean.

---

## 2. Firebase Analytics Mobile Standards

- **Shared Cross-Platform Naming**: Always use `snake_case` (<= 40 chars) identical across Android and iOS:
  - Screen/flow events: `onboarding_started`, `onboarding_completed`, `paywall_viewed`, `trial_started`, `purchase_completed`
  - Feature events: `<domain>_<action>` (e.g., `entry_created`, `media_uploaded`, `reminder_enabled`)
- **PII Prohibition**: Never log emails, phone numbers, raw tokens, or user-entered free text in event parameters. Use opaque internal IDs only if needed.
- **Verification**:
  - Android: `adb shell setprop debug.firebase.analytics.app <package_name>` → inspect in Firebase Console **DebugView**.
  - iOS: Launch argument `-FIRAnalyticsDebugEnabled` in Xcode scheme → inspect in **DebugView**.

---

## 3. Environment Separation (`dev` vs `release`)

Always isolate development telemetry and push notifications from production Firebase projects:

- **Android (`app/src/<flavor>/`)**:
  - Place `app/src/dev/google-services.json` and `app/src/release/google-services.json` with matching flavor `applicationIdSuffix ".dev"` on the `dev` flavor.
- **iOS (Xcode Build Phase Script)**:
  - Keep `GoogleService-Info-Dev.plist` and `GoogleService-Info-Release.plist` outside the copy-bundle phase, and run a **Run Script** build phase before *Copy Bundle Resources* that copies the matching file to `${BUILT_PRODUCTS_DIR}/${PRODUCT_NAME}.app/GoogleService-Info.plist` based on `${CONFIGURATION}`.
- **Secrets**: Keep `GoogleService-Info*.plist` / `google-services.json` scoped appropriately, and **never** commit Firebase service-account JSON keys (`*.json` private keys) to Git.
