import { Select } from "../../../design/Select";
import { useCopy } from "../../../i18n/CopyProvider";
import type { AppCommand } from "../../../bridge/generated";
import type { NoteLibrarySnapshot } from "../../../bridge/generated/NoteLibrarySnapshot";
import { refusalText, seriesRefusals } from "../../../state/library-refusal";

import styles from "./EventTemplate.module.css";
import { useHeldChoice } from "../../../state/use-held-choice";

const GENERAL = "general";

/**
 * «Plantilla de la nota»: the template the notes of this event and its
 * series are written with. Choosing General removes the assignment. A list
 * not read yet says nothing; it is never shown as General.
 */
export function EventTemplate({
  calendarItemId,
  library,
  send,
}: {
  calendarItemId: string;
  library: NoteLibrarySnapshot | null | undefined;
  send: (command: AppCommand) => Promise<unknown> | void;
}) {
  const es = useCopy();
  return (
    <section aria-label={es.library.noteTemplate} className={styles.section}>
      <TemplateState calendarItemId={calendarItemId} library={library} send={send} />
    </section>
  );
}

function TemplateState({
  calendarItemId,
  library,
  send,
}: {
  calendarItemId: string;
  library: NoteLibrarySnapshot | null | undefined;
  send: (command: AppCommand) => Promise<unknown> | void;
}) {
  const es = useCopy();
  if (library?.templates.state === "failed") {
    return (
      <p className={styles.single} role="status">
        {es.library.templatesFailed}
      </p>
    );
  }
  if (library?.templates.state !== "available" || library.links.state !== "available") return null;
  const assigned =
    library.assignments.find((link) => link.calendar_item_id === calendarItemId)?.template_id ??
    GENERAL;
  return (
    <>
      <TemplateSelect
        assigned={assigned}
        calendarItemId={calendarItemId}
        library={library}
        send={send}
      />
      {seriesRefusals(library.refusals, calendarItemId).map((refusal, index) => (
        <p className={styles.alert} key={index} role="alert">
          {refusalText(refusal)}
        </p>
      ))}
    </>
  );
}

function TemplateSelect({
  assigned,
  calendarItemId,
  library,
  send,
}: {
  assigned: string;
  calendarItemId: string;
  library: NoteLibrarySnapshot;
  send: (command: AppCommand) => Promise<unknown> | void;
}) {
  const es = useCopy();
  // The template chosen stays shown until the library is read again with it.
  const template = useHeldChoice(assigned, send);
  return (
    <>
      <Select
        className={styles.select}
        label={es.library.noteTemplate}
        onChange={(value) =>
          template.choose(value, {
            command: "note_library",
            request: {
              action: "assign",
              calendar_item_id: calendarItemId,
              template_id: value === GENERAL ? null : value,
            },
          })
        }
        options={library.items.map((item) => ({ value: item.id, label: item.name }))}
        value={template.shown}
      />
      <p className={styles.help}>{es.library.noteTemplateHint}</p>
    </>
  );
}
