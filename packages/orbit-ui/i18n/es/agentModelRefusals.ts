import { numberFormat } from "../locale";
import { count, text, type Numbers } from "./refusalNumbers";

const figure = numberFormat().format;

export const agentModelRefusals: Record<string, (numbers: Numbers) => string | undefined> = {
  agent_model_id_length: (n) => {
    const size = count(n, "characters");
    const min = count(n, "min_characters");
    const max = count(n, "max_characters");
    if (size === undefined || min === undefined || max === undefined) return undefined;
    return `El ID del modelo tiene ${figure(size)} caracteres. Debe tener entre ${figure(min)} y ${figure(max)}.`;
  },
  agent_model_id_encoding: (n) => {
    const size = count(n, "characters");
    return size === undefined
      ? undefined
      : `El ID del modelo tiene ${figure(size)} caracteres y contiene Unicode inválido.`;
  },
  agent_model_not_offered: (n) => {
    const model = text(n, "model");
    const models = count(n, "count");
    if (model === undefined || models === undefined) return undefined;
    return `«${model}» queda fuera de los ${figure(models)} modelos disponibles para este asistente.`;
  },
  agent_model_in_use: (n) => {
    const model = text(n, "model");
    const agents = count(n, "count");
    if (model === undefined || agents === undefined) return undefined;
    return `${figure(agents)} asistentes usan «${model}». Cambia su modelo antes de quitarlo o desactivar sus herramientas.`;
  },
  agent_model_managed_externally: () => "Este asistente elige su propio modelo.",
  agent_model_adapter_missing: () =>
    "Falta el runtime de Codex. Comprueba su instalación en el hub.",
  agent_model_catalogue_rpc: (n) => {
    const code = count(n, "rpc_code");
    return code === undefined
      ? "Codex rechazó la consulta de modelos."
      : `Codex rechazó la consulta de modelos (RPC ${figure(code)}).`;
  },
  agent_model_catalogue_timeout: (n) => {
    const deadline = count(n, "timeout_ms");
    return deadline === undefined
      ? undefined
      : `Codex no enumeró sus modelos en ${figure(deadline / 1000)} segundos.`;
  },
  agent_model_catalogue_invalid: (n) => {
    const models = count(n, "count");
    return models === undefined
      ? undefined
      : `El catálogo de Codex era inválido tras leer ${figure(models)} entradas de modelos.`;
  },
  agent_model_catalogue_too_large: (n) => {
    const models = count(n, "count");
    const max = count(n, "max_count");
    return models === undefined || max === undefined
      ? undefined
      : `Codex enumeró ${figure(models)} modelos. Orbit puede mostrar hasta ${figure(max)}.`;
  },
  agent_models_busy: (n) => {
    const processes = count(n, "processes");
    const listings = count(n, "catalogues");
    const max = count(n, "max_processes");
    if (processes === undefined || listings === undefined || max === undefined) return undefined;
    return `Codex está ocupado (${figure(processes)} procesos de conversación, ${figure(listings)} consultas de modelos, máximo ${figure(max)} procesos).`;
  },
};
