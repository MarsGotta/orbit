import { overlayContent } from "../../design/test-overlay-dom";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Attachment } from "../../bridge/generated/Attachment";
import type { ChatMessage } from "../../bridge/generated/ChatMessage";
import { shadowScreen, shadowWithin } from "../../test-shadow-screen";
import { MessageList } from "./MessageList";

// A message shows what it carried: images as thumbnails and a PDF as a chip,
// both opening in the full-screen viewer (the PDF in WebKit's own viewer),
// any other file with «Abrir» and «Mostrar en Finder». A file that cannot be
// loaded says why.

const bridge = vi.hoisted(() => ({
  addAttachment: vi.fn(),
  attachmentBytes: vi.fn(),
  openAttachment: vi.fn(),
  chooseFiles: vi.fn(),
  onFilesDropped: vi.fn(),
  copyImage: vi.fn(),
}));
vi.mock("../../bridge/attachments", () => bridge);

const plano: Attachment = {
  id: "a-plano",
  name: "plano.png",
  kind: "image",
  mime: "image/png",
  bytes: 2_048,
};
const fachada: Attachment = {
  id: "a-fachada",
  name: "fachada.jpg",
  kind: "image",
  mime: "image/jpeg",
  bytes: 4_096,
};
const informe: Attachment = {
  id: "a-informe",
  name: "informe.pdf",
  kind: "pdf",
  mime: "application/pdf",
  bytes: 3 * 1024 * 1024,
  pages: 12,
};
const notas: Attachment = {
  id: "a-notas",
  name: "notas.txt",
  kind: "text",
  mime: "text/plain",
  bytes: 512,
};

function message(id: string, attachments: Attachment[]): ChatMessage {
  return {
    id,
    role: "user",
    text: "Adjunto",
    at_ms: 1_700_000_000_000,
    streaming: false,
    voice: null,
    receipts: [],
    attachments,
  };
}

let nearViewport = true;
const visibility = new Map<Element, (visible: boolean) => void>();
const blobs: Blob[] = [];
const revoked: string[] = [];

beforeEach(() => {
  nearViewport = true;
  visibility.clear();
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(private callback: IntersectionObserverCallback) {}
      observe(target: Element) {
        const update = (isIntersecting: boolean) =>
          this.callback(
            [{ target, isIntersecting } as IntersectionObserverEntry],
            this as unknown as IntersectionObserver,
          );
        visibility.set(target, update);
        if (nearViewport) update(true);
      }
      disconnect() {}
    },
  );
  blobs.length = 0;
  revoked.length = 0;
  URL.createObjectURL = vi.fn((blob: Blob) => {
    blobs.push(blob);
    return `blob:orbit/${blobs.length}`;
  });
  URL.revokeObjectURL = vi.fn((url: string) => void revoked.push(url));
  bridge.attachmentBytes.mockImplementation((id: string) =>
    Promise.resolve(new TextEncoder().encode(id).buffer),
  );
  bridge.openAttachment.mockResolvedValue(undefined);
  bridge.copyImage.mockResolvedValue(undefined);
});

afterEach(() => {
  // Unmounting frees the blob URLs, so it comes before the stubs go.
  cleanup();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(URL, "createObjectURL");
  Reflect.deleteProperty(URL, "revokeObjectURL");
});

function show(messages: ChatMessage[]) {
  return render(<MessageList messages={messages} send={() => undefined} />);
}

describe("images", () => {
  it("shows thumbnails of the bytes, loaded once, and frees them when gone", async () => {
    const view = show([message("1", [plano, fachada])]);
    const thumbnail = await screen.findByRole("img", { name: "plano.png" });
    expect(thumbnail.getAttribute("src")).toMatch(/^blob:orbit\//);
    await screen.findByRole("img", { name: "fachada.jpg" });
    expect(bridge.attachmentBytes).toHaveBeenCalledTimes(2);
    expect(blobs.map((blob) => blob.type)).toEqual(["image/png", "image/jpeg"]);
    view.unmount();
    expect(revoked).toHaveLength(2);
  });

  it("opens the viewer, moves between the images of the conversation, copies and closes", async () => {
    show([message("1", [plano]), message("2", [notas, fachada])]);
    await userEvent.click(await screen.findByRole("button", { name: "Ver plano.png" }));
    const viewer = await overlayContent("plano.png");
    expect(viewer.textContent).toContain("Imagen · 2 KB · 1 de 2");
    expect(within(viewer).getByRole("button", { name: "Anterior" })).toHaveProperty(
      "disabled",
      true,
    );
    await userEvent.click(within(viewer).getByRole("button", { name: "Siguiente" }));
    await overlayContent("fachada.jpg");
    fireEvent.keyDown(within(viewer).getByRole("button", { name: "Anterior" }), {
      key: "ArrowLeft",
    });
    await overlayContent("plano.png");
    await userEvent.click(within(viewer).getByRole("button", { name: "fachada.jpg" }));
    const second = await overlayContent("fachada.jpg");
    expect(within(second).getByRole("button", { name: "Siguiente" })).toHaveProperty(
      "disabled",
      true,
    );
    await userEvent.click(await within(second).findByRole("button", { name: "Copiar imagen" }));
    expect(bridge.copyImage).toHaveBeenCalledWith(
      new TextEncoder().encode("a-fachada").buffer,
      "image/jpeg",
    );
    expect(await within(second).findByText("✓ Copiada")).toBeTruthy();
    fireEvent(
      shadowScreen.getByRole("dialog", { name: "fachada.jpg" }),
      new Event("cancel", { cancelable: true }),
    );
    await waitFor(() => expect(shadowScreen.queryByRole("dialog")).toBeNull());
    expect(bridge.attachmentBytes).toHaveBeenCalledTimes(6);
  });

  it("says «Abriendo…» while macOS opens the file, and closes with «Cerrar»", async () => {
    let opened: () => void = () => undefined;
    bridge.openAttachment.mockImplementation(
      () =>
        new Promise<void>((resolve) => {
          opened = resolve;
        }),
    );
    show([message("1", [plano])]);
    await userEvent.click(await screen.findByRole("button", { name: "Ver plano.png" }));
    const viewer = await overlayContent("plano.png");
    await userEvent.click(within(viewer).getByRole("button", { name: "Abrir" }));
    expect(within(viewer).getByText("Abriendo…")).toBeTruthy();
    expect(bridge.openAttachment).toHaveBeenCalledWith("a-plano", false);
    await act(async () => opened());
    await userEvent.click(within(viewer).getByRole("button", { name: "Cerrar" }));
    expect(shadowScreen.queryByRole("dialog")).toBeNull();
  });

  it("a thumbnail that cannot be loaded says why instead of a broken image", async () => {
    bridge.attachmentBytes.mockRejectedValue({
      refusal: {
        code: "attachment",
        cause: { kind: "not_found", attachment_id: "a-plano" },
        retry: { kind: "after_fix" },
      },
    });
    show([message("1", [plano])]);
    expect(await screen.findByText(/Ese adjunto ya no está en el hub/)).toBeTruthy();
    expect(screen.queryByRole("img", { name: "plano.png" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Ver plano.png" })).toBeNull();
  });

  it("a thumbnail the stopped hub cannot give names the hub, not an internal failure", async () => {
    bridge.attachmentBytes.mockRejectedValue({
      refusal: { code: "hub_unreachable", since_ms: null, retry: { kind: "after_fix" } },
    });
    show([message("1", [plano])]);
    expect(
      await screen.findByText("Sin conexión con el hub: inténtalo con «plano.png» cuando vuelva."),
    ).toBeTruthy();
  });
});

describe("PDFs and other files", () => {
  it("shows a PDF's pages and size, and opens it in the viewer, in WebKit's own", async () => {
    show([message("1", [informe])]);
    const pdf = screen.getByRole("button", { name: "Ver informe.pdf" });
    await shadowWithin(pdf).findByText("12 páginas · 3 MB");
    await userEvent.click(pdf);
    const viewer = await overlayContent("informe.pdf");
    expect(viewer.textContent).toContain("PDF · 12 páginas · 3 MB · 1 de 1");
    const frame = await waitFor(() => {
      const element = viewer.querySelector("iframe");
      expect(element).not.toBeNull();
      return element as HTMLIFrameElement;
    });
    expect(frame.getAttribute("title")).toBe("informe.pdf");
    expect(frame.getAttribute("src")).toBe(`blob:orbit/${blobs.length}`);
    expect(blobs.at(-1)?.type).toBe("application/pdf");
    expect(within(viewer).queryByRole("button", { name: "Copiar imagen" })).toBeNull();
    await userEvent.click(within(viewer).getByRole("button", { name: "Mostrar en Finder" }));
    expect(bridge.openAttachment).toHaveBeenCalledWith("a-informe", true);
  });

  it("opens a file with the Mac's app or shows it in Finder", async () => {
    show([message("1", [notas])]);
    const text = screen.getByRole("group", { name: "notas.txt" });
    await shadowWithin(text).findByText("512 B");
    await userEvent.click(within(text).getByRole("button", { name: "Abrir" }));
    await userEvent.click(within(text).getByRole("button", { name: "Mostrar en Finder" }));
    expect(bridge.openAttachment.mock.calls).toEqual([
      ["a-notas", false],
      ["a-notas", true],
    ]);
  });
});

it("loads only near the viewport, releases on leaving, and reloads the original for the viewer", async () => {
  nearViewport = false;
  show([message("1", [plano, fachada])]);
  const thumbnail = screen.getByRole("button", { name: "Ver plano.png" });
  const slot = [...visibility.keys()].find((element) => element.contains(thumbnail))!;
  expect(bridge.attachmentBytes).not.toHaveBeenCalled();
  await act(async () => visibility.get(slot)?.(true));
  expect(await screen.findByRole("img", { name: "plano.png" })).toBeTruthy();
  expect(bridge.attachmentBytes.mock.calls).toEqual([[plano.id]]);
  const originalUrl = screen.getByRole("img").getAttribute("src");
  await act(async () => visibility.get(slot)?.(false));
  expect(screen.queryByRole("img")).toBeNull();
  expect(revoked).toContain(originalUrl);
  await act(async () => visibility.get(slot)?.(true));
  await screen.findByRole("img", { name: "plano.png" });
  expect(bridge.attachmentBytes.mock.calls).toEqual([[plano.id], [plano.id]]);
  await userEvent.click(screen.getByRole("button", { name: "Ver plano.png" }));
  const viewer = await overlayContent("plano.png");
  await within(viewer).findByRole("img", { name: "plano.png" });
  expect(bridge.attachmentBytes.mock.calls).toEqual([[plano.id], [plano.id], [plano.id]]);
  await act(async () => visibility.get(slot)?.(false));
  expect(within(viewer).getByRole("img")).toBeTruthy();
  await userEvent.click(within(viewer).getByRole("button", { name: "Cerrar" }));
  expect(screen.queryByRole("img")).toBeNull();
  expect(revoked).toHaveLength(3);
});

it("ignores thumbnail bytes that arrive after it leaves the viewport", async () => {
  nearViewport = false;
  let arrive: (bytes: ArrayBuffer) => void = () => undefined;
  bridge.attachmentBytes.mockImplementation(
    () =>
      new Promise<ArrayBuffer>((resolve) => {
        arrive = resolve;
      }),
  );
  show([message("1", [plano])]);
  const thumbnail = screen.getByRole("button", { name: "Ver plano.png" });
  const slot = [...visibility.keys()].find((element) => element.contains(thumbnail))!;
  await act(async () => visibility.get(slot)?.(true));
  await act(async () => visibility.get(slot)?.(false));
  await act(async () => arrive(new ArrayBuffer(2048)));
  expect(screen.queryByRole("img")).toBeNull();
  expect(URL.createObjectURL).not.toHaveBeenCalled();
});
