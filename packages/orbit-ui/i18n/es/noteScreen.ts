import { pluralRules } from "../locale";
import { numberFormat } from "../locale";
// The note of a meeting. Each step says where it stands and, when it failed,
// what to do; the hub's codes and numbers stay in the log.
import { listOf } from "./notes";

const left = (value: number) =>
  value === 0
    ? "Todo hecho"
    : pluralRules().select(value) === "one"
      ? "Queda 1 tarea"
      : `Quedan ${numberFormat().format(value)} tareas`;

const base = {
  noteScreen: {
    titleLabel: "Título de la reunión",
    titleNotOnHub: "Podrás renombrarla cuando la grabación termine de subirse al hub.",
    changesOnMac: "Hay cambios guardados en este Mac que el hub aún no tiene. Se envían solos.",
    whileRecording: "La nota se escribe al terminar la grabación.",
    withPeople: (names: string[]) => listOf([...names, "tú"]),
    minutes: (value: number) => `${numberFormat().format(value)} min`,
    hours: (hours: number, minutes: number) =>
      minutes === 0
        ? `${numberFormat().format(hours)} h`
        : `${numberFormat().format(hours)} h ${numberFormat().format(minutes)} min`,

    // How Orbit writes this note: proposals 8 and 9, nothing rewritten on a
    // mere change.
    // The harness reads the language as the second part (scripts/e2e-mac/checks.py).
    howLabel: (template: string, language: string | null, dictionaries: number) =>
      [
        `Plantilla: ${template}`,
        ...(language === null ? [] : [language]),
        ...(dictionaries === 0
          ? []
          : [
              pluralRules().select(dictionaries) === "one"
                ? "1 diccionario"
                : `${numberFormat().format(dictionaries)} diccionarios`,
            ]),
      ].join(" · "),
    howTitle: "Cómo escribe Orbit esta nota",
    // «Borrar reunión», in the note's menu, confirmed in place.
    meetingMenu: "Más",
    meetingMenuTitle: "Esta reunión",
    deleteMeeting: "Borrar reunión",
    deleteQuestion: "¿Borrar esta reunión?",
    deleteDetail:
      "Se borran el audio, la transcripción y la nota, en este Mac y en el hub. No se puede deshacer.",
    deleteWhenClosed: "Se borrará al terminar de cerrarse",
    template: "Plantilla",
    language: "Idioma de la reunión",
    dictionaries: "Diccionarios de palabras",
    noDictionaries: "Ninguno: la transcripción no corrige palabras",
    manageDictionaries: "Gestionar diccionarios en Ajustes",
    useForSeries: "Usar lo mismo en toda la serie",
    rewriteWarning: (language: string | null) =>
      `Orbit volverá a escribir la nota${language === null ? "" : ` y a transcribir la reunión en ${language}`}. Si cambiaste el resumen, tu versión queda guardada.`,
    rewriteNote: "Reescribir la nota",
    rewriting: (template: string) =>
      `Reescribiendo la nota con «${template}». Tu versión anterior queda guardada.`,
    retranscribing: (done: number, total: number) =>
      `Transcribiendo de nuevo… ${numberFormat().format(done)} de ${numberFormat().format(total)}`,
    templatesUnread: "Las plantillas aún no se han leído del hub.",
    templatesFailed: "No se pudieron leer las plantillas del hub.",
    dictionariesUnread: "Los diccionarios aún no se han leído del hub.",
    seriesRefused: (code: string) => seriesCodes[code],
    close: "Cerrar",
    save: "Guardar",
    redoSummary: "Rehacer resumen",
    redoSummaryTitle: "¿Rehacer el resumen?",
    redoSummaryBody: (template: string) =>
      `Orbit lo escribe de nuevo con la plantilla ${template} y la transcripción actual. Si lo cambiaste a mano, tu versión queda guardada.`,

    // Writing the note.
    preparing: "Orbit está preparando tu nota",
    preparingBody:
      "Suele tardar menos de un minuto. Puedes seguir con lo tuyo; te avisaremos cuando esté lista.",
    progressLabel: "Progreso",
    steps: {
      upload: {
        done: "Audio guardado",
        active: "Guardando el audio…",
        waiting: "Guardar el audio",
        failed: "No se pudo guardar el audio",
      },
      transcript: {
        done: "Transcripción lista",
        active: "Transcribiendo…",
        waiting: "Transcribir",
        failed: "No se pudo transcribir",
      },
      summary: {
        done: "Resumen escrito",
        active: "Escribiendo el resumen…",
        waiting: "Escribir el resumen",
        failed: "No se pudo escribir el resumen",
      },
    },
    hubUnavailable: "Sin conexión con el hub: sigue cuando vuelva.",
    noteFailed: "No se pudo escribir la nota",
    noSpeech: "No se oyó a nadie en esta grabación.",
    noteFailedBody: "El hub no pudo escribirla. Vuelve a intentarlo.",
    notConfigured:
      "El hub no tiene un modelo para escribir notas. Configúralo en el hub y vuelve a intentarlo.",
    notRequested: "Esta reunión aún no tiene nota. Pulsa «Rehacer resumen» para escribirla.",
    transcriptFailed: "No se pudo transcribir toda la reunión",
    transcriptFailedBody: "Parte del audio no se pudo transcribir. Vuelve a intentarlo.",
    retry: "Reintentar",

    // The parts of the note.
    partsLabel: "Partes de la nota",
    summaryTab: "Resumen",
    actionsTab: "Acciones",
    actionsTabCount: (value: number) => `Acciones · ${numberFormat().format(value)}`,
    transcriptTab: "Transcripción",
    privateTab: "Notas privadas",

    copySummary: "Copiar resumen",
    summaryLater: (template: string) =>
      `El resumen aparecerá aquí en cuanto se escriba, con las secciones de tu plantilla «${template}».`,
    decisions: "Decisiones",
    openTopics: "Temas abiertos",
    whoSpoke: "Quién habló",
    share: (name: string, percent: number) => `${name} ${numberFormat().format(percent)} %`,
    supersededAvailable: "Al reescribir la nota se apartó tu versión anterior.",
    restoreSuperseded: "Recuperar mi versión",
    edit: "Editar",
    done: "Listo",
    editSection: (name: string) => `Editar «${name}»`,
    sectionLabel: (name: string) => `Texto de «${name}»`,

    copyActions: "Copiar todas",
    actionsLeft: left,
    actionsLater:
      "Las tareas aparecerán cuando se escriba la nota, agrupadas por persona y con las tuyas primero.",
    noActions: "No salió ninguna tarea.",
    unassigned: "Sin asignar",
    you: "Tú",
    actionDue: (due: string) => `para el ${due}`,

    privateLabel: "Notas privadas",

    // The notice when a note is ready (proposal 7).
    ready: "Tu nota está lista",
    open: "Abrir",

    // The list's one line.
    listRecording: "Grabando",
    listUploading: "Guardando el audio…",
    listTranscribing: "Transcribiendo…",
    listTranscribed: "Transcripción lista",
    listTranscriptFailed: "No se pudo transcribir",
    listWriting: "Escribiendo la nota…",
    listFailed: "No se pudo escribir la nota",
  },
} as const;

// «Usar lo mismo en toda la serie» refused by the hub, by its code; nothing
// was saved. Other codes fall back to the library's or the dictionary's words.
const seriesCodes: Record<string, string | undefined> = {
  meeting_series_missing: "Esta reunión no pertenece a una serie del calendario.",
  recording_not_found: "El hub ya no tiene esta reunión.",
  hub_route_missing: "Tu hub aún no sabe guardar esto para la serie: actualízalo.",
};

export function noteScreenCopy(assistantName: string) {
  return {
    ...base,
    noteScreen: { ...base.noteScreen, askDeimos: `Preguntar a ${assistantName}` },
  } as const;
}
