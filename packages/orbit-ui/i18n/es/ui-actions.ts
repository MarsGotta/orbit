export function uiActionRefusal(code: string, facts: Record<string, number | undefined>): string {
  switch (code) {
    case "ui_action_revision":
      return `La interfaz está en la revisión ${facts.current_revision}. La acción usó la revisión ${facts.revision}.`;
    case "ui_action_bytes":
      return `La acción ocupa ${facts.bytes} bytes. El límite es de ${facts.max_bytes}.`;
    case "ui_action_fields":
      return `A la acción le faltan ${facts.missing} campos y le sobran ${facts.extra}.`;
    case "ui_action_value_type":
      return `Usa texto, números finitos o valores de sí/no para los ${facts.invalid} campos no válidos.`;
    case "ui_action_undeclared":
      return "Esta interfaz no declara esa acción.";
    case "ui_action_unbound":
      return facts.matches === undefined
        ? "Este control no ofrece esa acción."
        : `La referencia al control tiene ${facts.matches} coincidencias. Tiene que identificar uno solo.`;
    case "ui_action_surface":
      return "Este mensaje ya no contiene esa interfaz.";
    case "ui_action_opt_in":
      return "Esta conexión no admite acciones de interfaz.";
    case "too_many_waiting_turns":
      return `Con esta acción habría ${facts.count} turnos en cola. Solo pueden esperar ${facts.max}.`;
    case "session_not_found":
      return "Esta conversación no está disponible para este dispositivo.";
    case "operation_conflict":
      return "Este identificador de envío ya pertenece a otra solicitud.";
    case "outcome_unknown":
    case "receipt_lost":
      return "Orbit perdió la confirmación de esta acción. Comprueba la conversación antes de volver a enviarla.";
    case "turn_outcome_unknown":
      return "El resultado del turno anterior es incierto. Abre otra conversación o espera a que el hub lo confirme.";
    case "invalid_request":
      return "El hub no reconoció la solicitud de acción de interfaz.";
    case "revoked":
      return "El hub ha revocado este dispositivo.";
    case "quota_exceeded":
    case "storage_full":
      return "El hub no tiene espacio para guardar esta acción.";
    default:
      return "El hub no pudo abrir un turno para esta acción.";
  }
}
