import { HttpProvider } from "./HttpProvider";
import { MockProvider, type ModelProvider } from "./ModelProvider";

const selectedProvider = import.meta.env.VITE_MODEL_PROVIDER?.trim().toLowerCase() ?? "mock";

/**
 * Provider switch lives here. Set VITE_MODEL_PROVIDER=mock or http in .env,
 * or change the default branch below.
 */
export const modelProvider: ModelProvider = selectedProvider === "http"
  ? new HttpProvider()
  : new MockProvider();
