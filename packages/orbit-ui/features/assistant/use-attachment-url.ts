import { createContext, useContext, useEffect, useState } from "react";
import { attachmentBytes } from "../../bridge/attachments";
import type { Attachment } from "../../bridge/generated/Attachment";
import { refusalOf } from "../../bridge/refusal";
import { attachmentFailure } from "./attachment-drafts";

export interface Gallery {
  /** Original bytes, held only by their mounted thumbnail or viewer. */
  bytes: (attachmentId: string) => Promise<ArrayBuffer>;
  /** Opens the viewer on an image or a PDF, among the conversation's. */
  view: (attachment: Attachment) => void;
}

export const GalleryContext = createContext<Gallery>({
  bytes: attachmentBytes,
  view: () => undefined,
});

/** An attachment as a blob URL of its bytes, freed when it is no longer shown. */
type LoadedAttachment =
  | { state: "loading" }
  | { state: "ready"; url: string; bytes: ArrayBuffer }
  | { state: "failed"; text: string };

export function useAttachmentUrl(attachment: Attachment, mime = attachment.mime) {
  const { bytes } = useContext(GalleryContext);
  const [loaded, setLoaded] = useState<LoadedAttachment>({ state: "loading" });
  const { id, name } = attachment;
  useEffect(() => {
    setLoaded({ state: "loading" });
    let url: string | undefined;
    let gone = false;
    bytes(id).then(
      (data) => {
        if (gone) return;
        url = URL.createObjectURL(new Blob([data], { type: mime }));
        setLoaded({ state: "ready", url, bytes: data });
      },
      (error: unknown) => {
        if (!gone) setLoaded({ state: "failed", text: attachmentFailure(refusalOf(error), name) });
      },
    );
    return () => {
      gone = true;
      if (url !== undefined) URL.revokeObjectURL(url);
    };
  }, [bytes, id, mime, name]);
  return loaded;
}

export function useGallery(): Gallery {
  return useContext(GalleryContext);
}
