import { Select } from "../../design/Select";
import { useCopy } from "../../i18n/CopyProvider";
import type { TranscriptionModel } from "../../bridge/generated/TranscriptionModel";

export function TranscriptionModelChoice({
  model,
  onChange,
}: {
  model?: TranscriptionModel;
  onChange: (model?: TranscriptionModel) => void;
}) {
  const inlineCopy = useCopy().settingsInline;
  const modelCopy = useCopy().extras.transcription;
  return (
    <>
      <Select
        label={modelCopy.compare}
        onChange={(value) => onChange((value as TranscriptionModel) || undefined)}
        options={[
          { value: "", label: inlineCopy.hubModel },
          { value: "whisper", label: modelCopy.whisper },
          { value: "mai", label: modelCopy.mai },
        ]}
        value={model ?? ""}
      />
      {model === "mai" && <span>{modelCopy.privacy}</span>}
    </>
  );
}
