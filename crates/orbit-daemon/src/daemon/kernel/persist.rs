//! What the kernel stores after a decision: what the state's change asks of
//! the disk (`DurableState::saving_since`), against the last state handed to
//! the writer, and the closure a replaced recording leaves behind.
use super::super::store_actor::StoreActor;
use super::super::*;
use orbit_core::DurableState;
use orbit_core::Saving;
use orbit_core::authority::AuthorityChange;

/// The last state handed to the storage actor, by the only two ways there
/// are to save one: waiting for the disk ([`Self::save`]) or not
/// ([`Self::save_soon`]). Each keeps it up to date; nobody else does.
///
/// What it holds is on disk or the writer owes it: a snapshot the disk
/// refuses stays with the writer, which tries it again until a newer one
/// takes its place. So a refusal is told to whoever waited for it, and later
/// decisions neither wait for it again nor fail because of it.
pub(in crate::daemon) struct Persisted {
    last: DurableState,
}

impl Persisted {
    pub(in crate::daemon) fn new(state: &State) -> Self {
        Self {
            last: state.durable.clone(),
        }
    }

    /// Saves `state` and waits until it is on disk.
    #[track_caller]
    pub(in crate::daemon) fn save<'a>(
        &'a mut self,
        store: &'a StoreActor,
        state: &'a State,
    ) -> impl std::future::Future<Output = Result<()>> + 'a {
        let saving = store.snapshot(state);
        async move {
            let saved = saving.await;
            if saved.is_ok() {
                self.last.clone_from(&state.durable);
            } else {
                // The writer keeps it, unless it never got it: then this
                // fails too, and the next decision asks for it again.
                let _ = self.save_soon(store, state);
            }
            saved
        }
    }

    /// Hands `state` to the writer without waiting: it joins the ones that
    /// come within the writer's interval. Fails only when the writer could
    /// not take it.
    #[track_caller]
    pub(in crate::daemon) fn save_soon(&mut self, store: &StoreActor, state: &State) -> Result<()> {
        store.defer_snapshot(state)?;
        self.last.clone_from(&state.durable);
        Ok(())
    }

    /// What `state` asks of the disk since the last one handed to the writer.
    pub(super) fn owes(&self, state: &State) -> Saving {
        state.durable.saving_since(&self.last)
    }

    /// Saves `state` as its change since the last one asks, waiting for the
    /// disk only when losing it would lose data or authority.
    pub(super) async fn save_changes(&mut self, store: &StoreActor, state: &State) -> Result<()> {
        match self.owes(state) {
            Saving::Nothing => Ok(()),
            Saving::Soon => {
                // Not taken by the writer, it is asked for again by the next
                // decision: never a reason to undo this one.
                let _ = self.save_soon(store, state);
                Ok(())
            }
            Saving::Before => self.save(store, state).await,
        }
    }
}

/// A recording that ended in place: closed, and idle or interrupted.
pub(super) fn closed(state: &State) -> bool {
    state.durable.capture.recording.as_ref().is_some_and(|r| {
        r.ended_at_ms.is_some() && matches!(r.phase, CapturePhase::Idle | CapturePhase::Interrupted)
    })
}

/// Whether a decision the disk refuses is undone: one with no authority
/// change, or one that only changed the conversation or interrupted it. The
/// end of a turn is not: it has happened on the hub, and undoing it would
/// leave alive here a turn nothing will ever end.
pub(super) fn undoable(change: Option<AuthorityChange>, ended_by_the_hub: bool) -> bool {
    !ended_by_the_hub
        && matches!(
            change,
            None | Some(AuthorityChange::Conversation | AuthorityChange::Interrupt)
        )
}

impl Runtime {
    /// Stores the adopted decision: with the replaced recording's closure in
    /// one transaction, or alone, as its change asks. A failed store restores
    /// `undo`, the state before it.
    pub(super) async fn persist_decision(
        &mut self,
        closure: Option<Job>,
        undo: Option<State>,
    ) -> Result<()> {
        let stored = match closure {
            Some(job) => {
                let stored = self.store_actor.snapshot_with_job(&self.state, job).await;
                if stored.is_ok() {
                    self.persisted = Persisted::new(&self.state);
                    // This receipt covers the snapshot and replacement
                    // closure in one store transaction.
                    self.notes.head.touch();
                }
                stored
            }
            None => {
                self.persisted
                    .save_changes(&self.store_actor, &self.state)
                    .await
            }
        };
        if stored.is_err()
            && let Some(previous) = undo
        {
            self.state.adopt(previous);
            // In place of the refused one, which the writer would write when
            // the disk recovers and a restart would find. It fails only
            // without a writer, and then neither is written.
            let _ = self.persisted.save_soon(&self.store_actor, &self.state);
        }
        stored
    }
}
