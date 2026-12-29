//! The state as the daemon holds it: anybody reads it, and only the kernel
//! changes what the core decided. Elsewhere in the daemon a write to it does
//! not compile; the few ways in are the methods below, and who may use each,
//! and why, is in `scripts/check/boundaries.toml`.
use orbit_core::notice::{Notice, Op};
use orbit_core::{State, Views};

#[derive(Debug)]
#[cfg_attr(test, derive(serde::Serialize), serde(transparent))]
pub(in crate::daemon) struct Held(State);

impl std::ops::Deref for Held {
    type Target = State;

    fn deref(&self) -> &State {
        &self.0
    }
}

impl PartialEq<State> for Held {
    fn eq(&self, other: &State) -> bool {
        self.0 == *other
    }
}

impl Held {
    /// The state a starting daemon recovered.
    pub(in crate::daemon) fn from_start(state: State) -> Self {
        Self(state)
    }

    /// The state a decision left, or the one before it when it is undone.
    pub(super) fn adopt(&mut self, state: State) {
        self.0 = state;
    }

    /// A stop is adopted before anything is saved or retired, whatever the
    /// disk says: a Mac that has not stopped is worse than a stop that a
    /// sudden end forgets.
    pub(in crate::daemon) fn adopt_stop(&mut self, state: State) {
        self.0 = state;
    }

    /// Says one notice. It decides nothing, so it is no event; the next
    /// decision saves it.
    pub(in crate::daemon) fn keep_notice(&mut self, notice: Notice) {
        self.0.set_notice(notice);
    }

    /// Adds a notice to the log without saying it over the last one.
    pub(in crate::daemon) fn log_notice(&mut self, notice: Notice) {
        self.0.durable.notice_log.record(notice);
    }

    /// The notices from here belong to `op`.
    pub(in crate::daemon) fn begin_notices(&mut self, op: Op) {
        self.0.durable.notice_log.begin_turn(op);
    }

    /// What the app is shown besides the state: never saved, and each
    /// domain's own.
    pub(in crate::daemon) fn views_mut(&mut self) -> &mut Views {
        &mut self.0.views
    }
}

/// A test writes the state it starts from. Only the library built without
/// tests is the daemon, and there this does not exist.
#[cfg(test)]
impl std::ops::DerefMut for Held {
    fn deref_mut(&mut self) -> &mut State {
        &mut self.0
    }
}
