import type { AppCommand } from "../../bridge/generated";
import type { QueuedMessage } from "../../bridge/generated/QueuedMessage";
import { Button } from "../../design/Button";
import { useCopy } from "../../i18n/CopyProvider";
import styles from "./QueuedMessages.module.css";

type Send = (command: AppCommand) => unknown;

function RemoveButton({ id, send }: { id: string; send: Send }) {
  const copy = useCopy().assistant.queue;
  return (
    <Button
      onClick={() => send({ command: "chat_queued", id, action: "remove" })}
      size={28}
      variant="ghost"
    >
      {copy.remove}
    </Button>
  );
}

/** One waiting message: its first lines, its files, why the hub refused it, and its two buttons. */
function QueuedItem({ message, send }: { message: QueuedMessage; send: Send }) {
  const copy = useCopy().assistant.queue;
  const files = message.attachments ?? [];
  return (
    <li
      aria-label={message.text}
      className={styles.item}
      data-refused={message.refused === undefined ? undefined : true}
    >
      <p className={styles.text} title={message.text}>
        {message.text}
      </p>
      {files.length > 0 && (
        <ul className={styles.files}>
          {files.map((attachment) => (
            <li className={styles.file} key={attachment.id} title={attachment.name}>
              {attachment.name}
            </li>
          ))}
        </ul>
      )}
      {message.refused !== undefined && (
        <p className={styles.refused} role="status">
          {copy.refused(message.refused)}
        </p>
      )}
      <div className={styles.actions}>
        <Button
          onClick={() => send({ command: "chat_queued", id: message.id, action: "send_now" })}
          size={28}
          variant="outline"
        >
          {copy.sendNow}
        </Button>
        <RemoveButton id={message.id} send={send} />
      </div>
    </li>
  );
}

/**
 * Those of other conversations, under the line that counts them: each only
 * with «Quitar», since it is sent only in its own conversation. One whose
 * conversation is gone would otherwise hold its place under the ceiling.
 */
function Elsewhere({ messages, send }: { messages: QueuedMessage[]; send: Send }) {
  const copy = useCopy().assistant.queue;
  if (messages.length === 0) return null;
  return (
    <>
      <p className={styles.title}>{copy.elsewhere(messages.length)}</p>
      <ol className={styles.list}>
        {messages.map((message) => (
          <li aria-label={message.text} className={styles.item} key={message.id}>
            <p className={styles.text} title={message.text}>
              {message.text}
            </p>
            <div className={styles.actions}>
              <RemoveButton id={message.id} send={send} />
            </div>
          </li>
        ))}
      </ol>
    </>
  );
}

/**
 * «En cola»: what the person sent while the agent worked, above the box, in
 * the order it will go. Each message shows its first lines (all of it on
 * hover), its files, why the hub did not take it if it did not, «Enviar
 * ya» and «Quitar». Then how many wait in other conversations, each with
 * «Quitar», so none waits unseen.
 */
export function QueuedMessages({
  elsewhere,
  queued,
  send,
}: {
  elsewhere: QueuedMessage[];
  queued: QueuedMessage[];
  send: Send;
}) {
  const copy = useCopy().assistant.queue;
  if (queued.length === 0 && elsewhere.length === 0) return null;
  return (
    <section aria-label={copy.title} className={styles.queue}>
      <h3 className={styles.title}>{copy.title}</h3>
      {queued.length > 0 && (
        <ol className={styles.list}>
          {queued.map((message) => (
            <QueuedItem key={message.id} message={message} send={send} />
          ))}
        </ol>
      )}
      <Elsewhere messages={elsewhere} send={send} />
    </section>
  );
}
