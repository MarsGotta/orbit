import { getCopy } from "../../i18n";
import type { Attachment } from "../../bridge/generated/Attachment";

/** «2 páginas · 1,5 MB»: what the chip and the viewer say of a file. */
export function fileFacts(attachment: Attachment): string {
  const facts = [getCopy().extras.fileSize(attachment.bytes)];
  if (attachment.pages !== undefined) facts.unshift(getCopy().attachments.pages(attachment.pages));
  return facts.join(" · ");
}
