---
name: ios-tuist-mvi-architecture
description: >-
  Architectural guide for Swift 6 + SwiftUI iOS apps built with Tuist 4.x multi-module
  projects, Native @Observable MVI stores, StoreKit 2 direct verification with Cloudflare
  Workers / ASSN v2, WidgetKit + ActivityKit (Live Activity / Dynamic Island), and
  iOS 26+ AlarmKit / iOS 18 Time-Sensitive hybrid alarms. Activate when scaffolding,
  implementing, or reviewing iOS multi-module projects, MVI state management, StoreKit 2
  billing, widgets, Live Activities, or App Store compliance.
metadata:
  author: a20
  last-updated: '2026-12-19'
  keywords:
  - ios
  - swift6
  - swiftui
  - tuist
  - mvi
  - observable
  - storekit2
  - widgetkit
  - activitykit
  - alarmkit
---

# iOS Tuist + Native `@Observable` MVI Architecture

Standard blueprint for Swift 6 / SwiftUI iOS applications targeting iOS 18.0+ with minimal external dependencies and Cloudflare Workers backends.

---

## 1. Tuist 4.x Multi-Module & Environment Layout

Use Tuist to declare projects in Swift and keep `.xcodeproj` / `.xcworkspace` out of Git.

```text
ios/
├── Tuist.swift                         # Swift 6, iOS 18.0+ deployment target
├── Workspace.swift
├── Tuist/
│   ├── Package.swift                   # Centralized SPM dependencies
│   └── ProjectDescriptionHelpers/      # Shared Target / xcconfig / Signing helpers
├── Configs/
│   ├── Dev.xcconfig                    # Dev bundle IDs, app group, API URL
│   └── Release.xcconfig                # Prod bundle IDs, app group, API URL
├── Resources/Firebase/                 # Git-ignored GoogleService-Info-{Dev,Release}.plist
└── Projects/
    ├── App/                            # Composition root, DI container, AppRouter, DeepLink
    ├── WidgetExtension/                # WidgetKit + ActivityKit Live Activity + AlarmKit UI
    ├── Features/*                      # Independent UI feature modules
    ├── DesignSystem/                   # Theme colors, typography, spacing, shared components
    ├── Domain/                         # Pure Swift (Foundation only): entities, repo protocols
    ├── Data/                           # URLSession client, SwiftData cache, repo impls
    └── Core/                           # Keychain, AppGroup store, StoreKit 2, AlarmScheduler
```

### Dependency Rules
- `App` → `Features/*`, `Data`, `Core`
- `WidgetExtension` → `DesignSystem`, `Core` (keep lightweight to respect the ~30MB widget memory limit)
- `Features/*` → `Domain`, `DesignSystem`, `Core` (never import sibling `Features/*` or `Data`)
- `Data` → `Domain`, `Core`
- `Core` → `Domain`
- `Domain` → `Foundation` ONLY (zero `SwiftUI`, `UIKit`, `SwiftData`, or SDK imports)

### Environment Separation
- Separate `Dev` (`.dev` suffix) and `Release` configurations via `.xcconfig` files and App Groups (`group.<bundleId>.dev` vs `group.<bundleId>`).
- Copy the matching `GoogleService-Info-{Dev,Release}.plist` to `GoogleService-Info.plist` in a Build Phase script; keep plist files git-ignored.

---

## 2. Swift 6 Native `@Observable` MVI Pattern

Mirror unidirectional `State / Intent / Effect` cleanly with `@Observable` and Swift 6 Strict Concurrency:

- `State`: `Equatable & Sendable` immutable `struct`
- `Intent`: `Sendable` `enum` representing all user/lifecycle actions
- `Effect`: `Sendable` `enum` delivered via `AsyncStream<Effect>` for one-off navigation, alerts, or haptics
- `Store`: `@MainActor @Observable final class` exposing `private(set) var state: State` and `func send(_ intent: Intent)`

```swift
@MainActor
public protocol MVIStore: AnyObject, Sendable {
    associatedtype State: Equatable & Sendable
    associatedtype Intent: Sendable
    associatedtype Effect: Sendable

    var state: State { get }
    var effects: AsyncStream<Effect> { get }
    func send(_ intent: Intent)
}
```

### Implementation Rules
1. **Stateless Repositories:** Repositories expose `async throws` methods or cold `AsyncStream`, never observable UI state.
2. **No Dummy Default Closures:** Screen/component action callbacks must never default to `{}`—require callers or routers to wire every action explicitly.
3. **Concurrency & Safety:** Preserve `CancellationError` (never swallow it in generic `catch`), offload heavy I/O or image/EXIF work off `@MainActor`, and ban `!`, `try!`, and `as!` in production paths.
4. **Tokens & Secrets:** Store JWTs and sensitive credentials in Keychain (`Security`), never `UserDefaults`.

---

## 3. StoreKit 2 + Workers Direct Verification Pattern

When integrating StoreKit 2 directly with Cloudflare Workers + D1 (without a third-party billing proxy):

1. **Product Loading:** Fetch subscriptions via `Product.products(for: productIds)` and compute annual savings dynamically from localized prices.
2. **Purchase with Account Binding:** Pass `.appAccountToken(userUUID)` in `product.purchase(options:)` so App Store Server API / ASSN v2 webhooks can associate transactions with your backend user.
3. **JWS Verification & Server Sync:** Verify `VerificationResult<Transaction>` locally, send `signedTransactionInfo` / `transactionId` / `originalTransactionId` to the backend (`POST /v1/subscriptions/verify` with `platform: "ios"`), and call `await transaction.finish()` only after server acknowledgment (or handle `OWNED_BY_OTHER` transfer flow).
4. **Background Updates:** Launch an app-lifecycle `Task` listening to `Transaction.updates` to catch renewals, billing recovery, family sharing changes, and revocations.
5. **Pre-Paid-Account Local Testing:** Before enrolling in the paid Apple Developer Program, attach an Xcode `.storekit` configuration file to the Debug scheme to test purchase sheets, renewals, cancellations, and restore flows end-to-end locally.

---

## 4. WidgetKit, ActivityKit & Hybrid AlarmKit Patterns

### App Group Snapshot Sync
- Maintain a single atomic JSON snapshot store in the shared App Group container (`FileManager.default.containerURL(forSecurityApplicationGroupIdentifier:)`).
- After any mutation (routine completion, edit, theme change), update the snapshot and call `WidgetCenter.shared.reloadAllTimelines()`.
- Route widget taps via custom URL scheme (`app://...`) through a central `AppRouter` that enforces auth/subscription guards before navigating.

### Focus Timer Live Activity (`ActivityKit`)
- Render countdowns with `Text(timerInterval: start...end, countsDown: true)` inside Lock Screen and Dynamic Island (`compactLeading`, `compactTrailing`, `minimal`, `expanded`) so the OS ticks the timer without wakeups.
- End or update `Activity<FocusTimerAttributes>` explicitly on pause, completion, logout, or account deletion.

### Hybrid Routine Alarms (iOS 26+ `AlarmKit` / iOS 18 Fallback)
- On `#available(iOS 26.0, *)`: request `AlarmManager.shared.requestAuthorization()`, schedule repeating/one-shot alarms via `AlarmManager`, and bind `AppIntents` actions for Lock Screen / Dynamic Island buttons.
- On iOS 18.x fallback: schedule `UNCalendarNotificationTrigger` with `interruptionLevel = .timeSensitive`, custom sound, and `UNNotificationCategory` actions. Keep both behind a single `AlarmScheduling` protocol in `Core`.

---

## 5. App Store Review Guardrails

- **Guideline 5.1.1(v) Account Deletion:** Store an encrypted Apple refresh token on signup/login (when `authorizationCode` is present) and call `https://appleid.apple.com/auth/revoke` inside `DELETE /v1/users/me`. Clear Keychain, SwiftData, App Group snapshots, scheduled alarms, and active Live Activities immediately.
- **Guideline 3.1.2 Subscription Disclosures:** Display billing period, localized price, auto-renewal/cancellation terms, **Restore Purchases**, Terms of Service, and Privacy Policy links on the paywall.
- **Guideline 3.1.1 Anti-Steering:** For users with an active subscription purchased on another OS, display neutral status and expiration date only—never link to or instruct users to pay/manage on external stores.
- **Guideline 4.8 & Privacy:** Use Apple's native `SignInWithAppleButton`, declare localized permission descriptions in `InfoPlist.xcstrings`, and ship an accurate `PrivacyInfo.xcprivacy` for Required Reason APIs (`UserDefaults` `CA92.1`, file timestamps `C617.1`, etc.).
