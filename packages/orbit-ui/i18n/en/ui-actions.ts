export function uiActionRefusal(code: string, facts: Record<string, number | undefined>): string {
  switch (code) {
    case "ui_action_revision":
      return `This interface is at revision ${facts.current_revision}. The action used revision ${facts.revision}.`;
    case "ui_action_bytes":
      return `The action contains ${facts.bytes} bytes. The limit is ${facts.max_bytes}.`;
    case "ui_action_fields":
      return `The action has ${facts.missing} missing fields and ${facts.extra} extra fields.`;
    case "ui_action_value_type":
      return `Use text, finite numbers or yes/no values for the ${facts.invalid} invalid fields.`;
    case "ui_action_undeclared":
      return "This interface does not declare that action.";
    case "ui_action_unbound":
      return facts.matches === undefined
        ? "This control does not offer that action."
        : `The action refers to a control with ${facts.matches} matches. Exactly one is required.`;
    case "ui_action_surface":
      return "This message no longer has that interface.";
    case "ui_action_opt_in":
      return "This connection does not support interface actions.";
    case "too_many_waiting_turns":
      return `This action would bring the queue to ${facts.count} turns. At most ${facts.max} can wait.`;
    case "session_not_found":
      return "This conversation is unavailable to this device.";
    case "operation_conflict":
      return "This submission ID already belongs to another request.";
    case "outcome_unknown":
    case "receipt_lost":
      return "Orbit lost confirmation of this action. Check the conversation before sending it again.";
    case "turn_outcome_unknown":
      return "The outcome of the previous turn is uncertain. Open a new conversation or wait for the hub to reconcile it.";
    case "invalid_request":
      return "The hub did not recognize the interface action request.";
    case "revoked":
      return "The hub has revoked this device.";
    case "quota_exceeded":
    case "storage_full":
      return "The hub has no room to save this action.";
    default:
      return "The hub could not start a turn for this action.";
  }
}
