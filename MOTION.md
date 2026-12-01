# Motion system

## Tokens and semantics

Shared implementation: `frontend/src/components/motion/index.tsx`.

| Token | Value | Purpose |
|---|---|---|
| fast | 160ms | hover/pressed states |
| normal | 250ms | component transitions and numeric updates |
| slow | 550ms | editorial reveal |
| easing | cubic-bezier(.22,1,.36,1) | smooth ease-out |
| spring | stiffness 330 / damping 30 | layout and dialogs |

Public title characters reveal through clipping with stagger and appear immediately with reduced motion. The landing page provides three stable links into the learning workflows. The editorial menu uses a paper edge and sequenced categories. Shared navigation indicators and layout animation keep selection continuity visible. Workspace animation should confirm state changes without holding up input.

## Engineering rules

Prefer transform and opacity for entrance and gesture animation. Use Motion layout/AnimatePresence for meaningful component transitions and CSS for hover. Do not use timers as business-state ownership. Network mutation success must update state regardless of animation. Stop pointer listeners, observers and subscriptions on unmount. Repeated clicks must not accumulate duplicate dialogs or writes.

Magnetic behavior is subtle and mouse-only. Touch targets retain their original layout and reachability. Drag feedback has keyboard alternatives. Markdown editing and repeated answer ratings must remain immediately responsive.

The site supports standard, enhanced and low motion. Operating-system reduced motion always takes priority. Low/reduced mode removes spatial travel and stagger; it still shows clear state changes. Theme selection is applied before rendering to prevent a light flash on a dark preference.

## Review protocol

Static screenshots verify resulting states. Playwright traces/video or consecutive frames verify actual transitions: title stagger, SVG line, paper menu, fast reopen, navigation, sidebar, theme, dialogs, tabs, search, task reordering, answer reveal, next question and feedback. Repeat interactions rapidly, leave during animation and run reduced-motion mode. Record only actually observed outcomes in docs/testing/INTERACTION_REVIEW.md.
