import { useCallback, useMemo, useState, type ReactNode } from "react";
import { attachmentBytes } from "../../bridge/attachments";
import type { Attachment } from "../../bridge/generated/Attachment";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import { useTrack } from "../../state/use-in-flight";
import { AttachmentViewer } from "./AttachmentViewer";
import { GalleryContext, type Gallery } from "./use-attachment-url";

/**
 * The viewer moves between the images and PDFs of the shown messages.
 * Successful full-file promises are not retained for the conversation.
 */
export function AttachmentGallery({
  children,
  messages,
}: {
  children: ReactNode;
  messages: ChatMessage[];
}) {
  const [open, setOpen] = useState<{ items: Attachment[]; index: number } | null>(null);
  const viewable = useMemo(
    () =>
      messages
        .flatMap((message) => message.attachments ?? [])
        .filter((a) => a.kind === "image" || a.kind === "pdf"),
    [messages],
  );
  const track = useTrack();
  const bytes = useCallback(
    (attachmentId: string) =>
      track("attachment_content", "assistant", () => attachmentBytes(attachmentId), "assistant"),
    [track],
  );
  const gallery = useMemo<Gallery>(
    () => ({
      bytes,
      view: (attachment) => {
        const index = viewable.findIndex((each) => each.id === attachment.id);
        setOpen(index >= 0 ? { items: viewable, index } : { items: [attachment], index: 0 });
      },
    }),
    [bytes, viewable],
  );
  return (
    <GalleryContext.Provider value={gallery}>
      {children}
      {open !== null && (
        <AttachmentViewer
          index={open.index}
          items={open.items}
          onClose={() => setOpen(null)}
          onMove={(index) => setOpen({ ...open, index })}
        />
      )}
    </GalleryContext.Provider>
  );
}
