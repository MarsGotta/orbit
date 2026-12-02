import { Select } from "../../design/Select";
import { useId } from "react";
import type { AppCommand } from "../../bridge/generated";
import { useCopy, useLanguage } from "../../i18n/CopyProvider";
import type { LanguageChoice } from "../../i18n/language";
import { Group, List, Row } from "../../shared/SettingsLayout";
import styles from "./SettingsView.module.css";

export function LanguageSetting({ send }: { send: (command: AppCommand) => unknown }) {
  const copy = useCopy();
  const { choice, select } = useLanguage();
  const id = useId();
  const choose = (language: LanguageChoice) => {
    void Promise.resolve(send({ command: "language_set", language })).then(
      (accepted) => {
        if (accepted !== false) select?.(language);
      },
      () => undefined,
    );
  };
  return (
    <Group label={copy.settings.language}>
      <List>
        <Row
          title={<label htmlFor={id}>{copy.settings.language}</label>}
          aside={
            <Select
              className={styles.select}
              id={id}
              label={copy.settings.language}
              labelHidden
              onChange={(value) => choose(value as LanguageChoice)}
              options={[
                { value: "system", label: copy.settings.systemLanguage },
                { value: "es", label: copy.settings.spanish },
                { value: "en", label: copy.settings.english },
              ]}
              value={choice}
            />
          }
        />
      </List>
    </Group>
  );
}
