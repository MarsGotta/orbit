import { expect, it, vi } from "vitest";

const loadMessageAttachments = vi.hoisted(() => vi.fn(() => ({ fileFacts: () => "" })));
vi.mock("./MessageAttachments", loadMessageAttachments);

it("loads the attachment viewer without loading the message attachment components", async () => {
  const { AttachmentViewer } = await import("./AttachmentViewer");

  expect(AttachmentViewer).toBeTypeOf("function");
  expect(loadMessageAttachments).not.toHaveBeenCalled();
});
