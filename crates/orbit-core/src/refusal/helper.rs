//! The link with the Mac's helper (`OrbitNative`): it is not running, its
//! reply cannot be read, or it refused with a code of its own.
use super::{Refusal, Retry};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[cfg_attr(feature = "ts", derive(ts_rs::TS))]
#[cfg_attr(
    feature = "ts",
    ts(export_to = "../../packages/orbit-ui/bridge/generated/")
)]
#[serde(rename_all = "snake_case")]
pub enum HelperCode {
    AccessibilityPermissionRequired,
    CalendarBusy,
    CalendarClockUnavailable,
    CalendarEventTooLarge,
    CalendarInvalidated,
    CalendarLimitExceeded,
    CalendarPermissionRequired,
    CalendarReadExpired,
    CalendarReadFailed,
    CalendarSelectionUnavailable,
    CaptureClockUnavailable,
    /// The helper does not hear the daemon (pipe closed, or no beat for
    /// longer than its silence bound); the next beat reconnects it.
    DaemonDisconnected,
    /// The helper is quitting: a new helper, not this one, can answer.
    HelperQuitting,
    InvalidCalendarRequest,
    InvalidScreenInventory,
    InvalidScreenshotDimensions,
    InvalidWindowBinding,
    InvalidWindowDimensions,
    PrivacyStopped,
    ScreenInventoryBusy,
    ScreenInventoryTooLarge,
    ScreenPermissionRequired,
    ScreenSelectionExpired,
    ScreenSelectionUnavailable,
    ScreenshotBusy,
    ScreenshotExpired,
    ScreenshotSdkFailed,
    ScreenshotTooLarge,
    SelectedTextChanged,
    SelectedTextClassificationIncomplete,
    SelectedTextEmpty,
    SelectedTextExpired,
    SelectedTextIdentityChanged,
    SelectedTextInvalidRange,
    SelectedTextInvalidText,
    SelectedTextLimit,
    SelectedTextNotExposed,
    SelectedTextSecureField,
    SelectedTextUnavailable,
    SelectedTextWindowAmbiguous,
    WindowIdentityChanged,
}

macro_rules! helper_refusals {
    ([$next:ident $(, $rest:ident)*] ; $($entries:tt)*) => {
        $next! { [$($rest),*] ; $($entries)*
            HelperReplyInvalid = 3 => "helper_reply_invalid" {
                field: String,
                expected: Expected,
                received_type: String,
            }, retry Retry::AfterFix;
            HelperRefused = 5 => "helper_refused" {
                #[serde(rename = "helper_code")]
                code: HelperCode,
            }, retry code.retry();
            HelperNotRunning = 15 => "helper_not_running", retry Retry::AfterFix;
        }
    };
}
pub(super) use helper_refusals;

impl HelperCode {
    /// When a refusal with this code may be asked again. A helper that does
    /// not hear the daemon hears it again at the next beat; every other code
    /// needs its cause fixed first (a permission, a window, a new helper).
    pub fn retry(self) -> Retry {
        match self {
            Self::DaemonDisconnected => {
                Retry::AfterMs(crate::wire::native::DAEMON_HEARTBEAT_INTERVAL_MS)
            }
            Self::AccessibilityPermissionRequired
            | Self::CalendarBusy
            | Self::CalendarClockUnavailable
            | Self::CalendarEventTooLarge
            | Self::CalendarInvalidated
            | Self::CalendarLimitExceeded
            | Self::CalendarPermissionRequired
            | Self::CalendarReadExpired
            | Self::CalendarReadFailed
            | Self::CalendarSelectionUnavailable
            | Self::CaptureClockUnavailable
            | Self::HelperQuitting
            | Self::InvalidCalendarRequest
            | Self::InvalidScreenInventory
            | Self::InvalidScreenshotDimensions
            | Self::InvalidWindowBinding
            | Self::InvalidWindowDimensions
            | Self::PrivacyStopped
            | Self::ScreenInventoryBusy
            | Self::ScreenInventoryTooLarge
            | Self::ScreenPermissionRequired
            | Self::ScreenSelectionExpired
            | Self::ScreenSelectionUnavailable
            | Self::ScreenshotBusy
            | Self::ScreenshotExpired
            | Self::ScreenshotSdkFailed
            | Self::ScreenshotTooLarge
            | Self::SelectedTextChanged
            | Self::SelectedTextClassificationIncomplete
            | Self::SelectedTextEmpty
            | Self::SelectedTextExpired
            | Self::SelectedTextIdentityChanged
            | Self::SelectedTextInvalidRange
            | Self::SelectedTextInvalidText
            | Self::SelectedTextLimit
            | Self::SelectedTextNotExposed
            | Self::SelectedTextSecureField
            | Self::SelectedTextUnavailable
            | Self::SelectedTextWindowAmbiguous
            | Self::WindowIdentityChanged => Retry::AfterFix,
        }
    }
}

impl Refusal {
    pub fn helper_reply_invalid(problem: crate::wire::native::NativeDecodeProblem) -> Self {
        Self::HelperReplyInvalid {
            field: problem.field,
            expected: format!("native_v1/{}", problem.command).into(),
            received_type: problem.observed_type.into(),
        }
    }
}
