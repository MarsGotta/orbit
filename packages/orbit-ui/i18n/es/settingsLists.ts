import { numberFormat } from "../locale";
import { getLocale } from "../locale";
/** Thousands with a dot, as Spanish writes them: 16.384. */
const number = (value: number) => value.toLocaleString(getLocale());

/** Settings' lists: the assistant's folders and what a detected call does. */
export const settingsLists = {
  // The assistant's folders: choosing one in the macOS panel, and its level,
  // is the whole permission; nothing here switches it on or off.
  folders: {
    section: "Carpetas de tus asistentes",
    help: "Las comparten todos tus asistentes. Con «Solo leer» pueden leer los archivos. Con «Leer y cambiar» también crearlos, editarlos, moverlos y mandarlos a la Papelera.",
    count: (count: number, max: number) =>
      `${numberFormat().format(count)} de ${numberFormat().format(max)}`,
    add: "Añadir carpeta",
    opening: "Abriendo…",
    remove: (name: string) => `Quitar ${name}`,
    removeLabel: "Quitar",
    empty: "Todavía no hay carpetas. Añade una para que los asistentes puedan usarla.",
    accessible: "Disponible",
    levels: { read: "Solo leer", change: "Leer y cambiar" },
    level: (name: string) => `Qué pueden hacer en ${name}`,
    renewing: "Pidiendo a macOS el permiso para cambiarla…",
    levelsUnreadable: "No se pudo leer su nivel guardado: cuenta como «Solo leer».",
    levelRefused: {
      readd: "Vuelve a añadir la carpeta.",
      helperNotRunning: "No se pudo cambiar: el ayudante de Orbit no está en marcha.",
      helperRestarted: "No se pudo cambiar: el ayudante de Orbit se reinició. Inténtalo de nuevo.",
      timeout: (seconds: number) =>
        `No se pudo cambiar: macOS no contestó en ${numberFormat().format(seconds)} s. Inténtalo de nuevo.`,
      helperFailed: (code: string) => `No se pudo cambiar: macOS no lo permitió (${code}).`,
      notSaved: "No se pudo guardar el nivel. Inténtalo de nuevo.",
    },
    unknown: "Comprobando…",
    unreadable: "No se pudieron leer las carpetas guardadas.",
    full: (max: number) =>
      `${numberFormat().format(max)} carpetas como máximo. Quita una para añadir otra.`,
    notReady: "Orbit todavía está arrancando",
    readdHint: "Quítala y vuelve a añadirla.",
    missing: "No se encuentra: se borró o su disco no está conectado.",
    notAFolder: "Ya no es una carpeta.",
    accessDenied: "macOS no deja abrirla.",
    tooLong: (bytes: number, max: number) =>
      `Su ruta ocupa ${number(bytes)} bytes; Orbit admite ${number(max)}.`,
    bookmarkTooLarge: (bytes: number, max: number) =>
      `Su marcador ocupa ${number(bytes)} bytes; Orbit admite ${number(max)}.`,
    disk: (name: string) => `Disco «${name}»`,
    // The folders of the home folder, as Finder names them in Spanish.
    homeFolders: { Desktop: "Escritorio", Documents: "Documentos", Downloads: "Descargas" },
  },
  // «Al detectar una llamada», a preference and not a permission.
  callSettings: {
    options: {
      notify: {
        label: "Avisarme (recomendado)",
        help: "Orbit te pregunta si quieres grabarla.",
      },
      record: {
        label: "Grabar sin preguntar",
        help: "Empieza a grabar sola y te avisa de que lo hace.",
      },
      nothing: { label: "No hacer nada", help: "Grabas tú cuando quieras." },
    },
  },
} as const;
