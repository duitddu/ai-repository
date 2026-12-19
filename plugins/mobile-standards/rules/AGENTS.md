# Mobile Engineering Standards & Guardrails

Follow these standards strictly across Android, iOS, Monetization, and Firebase integrations. Prioritize correctness, architectural cleanliness, and design fidelity over speed.

---

## 1. Accuracy Over Speed
- Never generate unverified, stubbed, or incomplete production code. Verify imports, types, and behavior against the actual project configuration.

---

## 2. Android & Kotlin (Jetpack Compose)

### Architecture & State Management
- **Clean Architecture**: Strictly separate Presentation, Domain, and Data layers. Keep `domain` pure Kotlin without Android framework or data-layer dependencies.
- **Repository & StateFlow Rule**:
  - Repositories must NEVER return `StateFlow`. Always return cold `Flow` or `DomainResult`.
  - In `ViewModel`, convert cold `Flow` to `StateFlow` via `stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), initialState)` to expose immutable `UiState`.
- **MVI / MVVM Unidirectional Data Flow (UDF)**: Define explicit immutable `UiState` data classes and `UiIntent` / `UiEvent` contracts. Use exhaustive `when` expressions for `sealed class` / `sealed interface` states without catch-all `else` branches.
- **Kotlin Safety & Concurrency**: Prefer `val` over `var`, avoid `!!` in favor of `?.`, `?:`, or explicit validation, never swallow `CancellationException`, and run I/O, DB, and network operations on `Dispatchers.IO` within structured scopes (`viewModelScope`, `rememberCoroutineScope`).

### Compose UI Strict Rules
1. **No Default Dummy Lambdas**: Composable screen/component event callbacks must NEVER have dummy default lambdas (e.g., `onActionClick: () -> Unit = {}` or `= null`). Force callers/navigation graphs to pass every event explicitly.
2. **No Inline Fully Qualified Names (FQN)**: Never write inline FQNs (e.g., `androidx.compose.foundation.layout.Arrangement.Center`). Extract all symbols into clean top-level `import` statements.
3. **Flat Compose Layout (No Unnecessary Nested `Box`)**: Avoid wrapping `Column` or `Row` in an outer `Box` solely for padding/background; apply modifiers directly to the inner container. Use `Modifier.then(...)` for conditional styling instead of duplicating layout trees in `if/else` blocks.
4. **Strict Design System & Figma Fidelity**: Strictly follow defined design tokens (`Theme`, `Color`, `Shape`, `Type`). Never invent unsolicited UI elements missing from design specs.

---

## 3. iOS & Swift (Swift 6 / SwiftUI)
- **Value Semantics & Protocols**: Prefer `struct` and `enum` over `class` for models and state; use focused protocols for dependency injection and testability.
- **Tuist & Clean Module Boundaries**: Keep `Domain` pure Swift (`Foundation` only) without `SwiftUI`, `UIKit`, `SwiftData`, or platform SDK dependencies. Avoid committing generated `.xcodeproj`/`.xcworkspace` files when using Tuist.
- **Unidirectional MVI & Strict View Callbacks**: Prefer lightweight SwiftUI Native `@Observable` MVI (`State: Equatable & Sendable`, `Intent: Sendable`, `Effect: Sendable`) for feature stores; never provide dummy default closures (`= {}`) on screen/component action callbacks.
- **Swift 6 Concurrency Safety**: Enforce `Sendable`, isolate UI state to `@MainActor`, use `actor` for shared mutable state, and use structured concurrency (`async let`, `TaskGroup`) with cancellation awareness.
- **Safety & Secrets**: Never use force unwraps (`!`), `try!`, or `as!` in production code paths—handle explicitly via `guard let`, `if let`, `??`, or `throws`. Store tokens and credentials in Keychain, never `UserDefaults`.
- **SwiftUI Architecture & Design Fidelity**: Use `@Observable` for state management, keep `body` lightweight and composable, and strictly follow defined design tokens without inventing unrequested UI.
- **App Store Compliance Defaults**: Always include `PrivacyInfo.xcprivacy` when using Required Reason APIs, revoke Sign in with Apple refresh tokens on account deletion (Guideline 5.1.1(v)), and avoid anti-steering language in subscription UIs (Guideline 3.1.1).

---

## 4. Monetization, Firebase & Cloudflare Integration
- **Server-Authoritative Subscriptions**: Treat client-side entitlement checks (`StoreKit 2`, Google Play `BillingClient`, or RevenueCat `CustomerInfo`) as UX hints only. Enforce authoritative subscription/entitlement state on Cloudflare Workers + D1—either via direct store verification (**StoreKit 2 + App Store Server API v2 / ASSN v2** and **Google Play Developer API v2 / RTDN**) or via RevenueCat webhooks.
- **RevenueCat Tooling Fallback**: When a RevenueCat MCP server is not connected, inspect and configure products/offerings/entitlements via the `rc` CLI, RevenueCat REST API, or dashboard guidance rather than blocking.
- **AdMob Safety**: Never hardcode live AdMob unit IDs or API secrets in source control. Use official test ad unit IDs during development and verify `app-ads.txt` and `google-mobile-ads-validate` checks before release.
- **Firebase Environment Separation**: Always separate `dev` and `release` Firebase configurations (`google-services.json` per Android build flavor and `GoogleService-Info-{Dev,Release}.plist` on iOS). Never commit private service-account keys or server secrets.
