//! The kernel's other entry, for what has already happened: a hole in the
//! audio, a sealed fragment, the helper gone. It is synchronous, so code on
//! the audio's path takes it, and it waits for nothing.
//!
//! [`Runtime::apply`] carries an order out: it waits for the disk before the
//! order takes effect and undoes it when the disk refuses. A fact cannot be
//! undone, and holding the audio, a cut or a stop until the disk answers
//! would lose what they protect. What a sudden end may take with it is the
//! writer's last interval.
use super::super::*;
use orbit_core::Saving;

impl Runtime {
    /// Adopts `fact` and saves it soon.
    #[track_caller]
    pub(in crate::daemon) fn observe(&mut self, fact: Event) -> Result<()> {
        // A decision or a stop under way has adopted a state it has not
        // saved yet, and waits for the disk to do it: handing that state over
        // here would take its wait, and its refusal, away.
        let deciding = self.persisted.owes(&self.state) == Saving::Before;
        self.adopt_fact(fact)?;
        if !deciding && self.persisted.owes(&self.state) != Saving::Nothing {
            // Not taken by the writer, the next decision asks for it again:
            // never a reason to say that it did not happen.
            let _ = self.persisted.save_soon(&self.store_actor, &self.state);
        }
        Ok(())
    }

    /// Adopts `fact` and does not save it: alone, only for what a decision's
    /// own retirements change, which is saved with the decision.
    ///
    /// A fact changes the state and nothing else. An event that asks for an
    /// effect or changes the authority is not one, and is not adopted: only
    /// `apply` carries those out, and a state that says «stopped» with the
    /// microphone open is worse than one that missed an event. It is logged
    /// with the place that sent it, and its caller gets the error, which is
    /// contained and said like any other of its event.
    #[track_caller]
    pub(in crate::daemon) fn adopt_fact(&mut self, fact: Event) -> Result<()> {
        let from = std::panic::Location::caller();
        let decision = decide(&self.state, fact, now())?;
        let effects = decision.effects.len();
        if effects > 0 || decision.authority_change.is_some() {
            let authority = format!("{:?}", decision.authority_change);
            self.log(
                "observed_fact_not_adopted",
                &[
                    ("from", &from.to_string()),
                    ("effects", &effects.to_string()),
                    ("authority_change", &authority),
                ],
            );
            anyhow::bail!(
                "An event observed at {from} asked for {effects} effects and the authority change {authority}; it was not adopted"
            );
        }
        // As `apply` does: the capture task hears of it first.
        self.disarm_capture_for(&decision.state);
        self.state.adopt(decision.state);
        Ok(())
    }
}
