import { HttpProvider } from "./HttpProvider";
import { MockProvider, type ModelProvider } from "./ModelProvider";

const selectedProvider = (
  import.meta.env.VITE_MODEL_PROVIDER ??
  import.meta.env.VITE_PROVIDER ??
  "http"
).trim().toLowerCase();

/**
 * Provider switch lives here. The default is the real HTTP backend.
 * Set VITE_MODEL_PROVIDER=mock only for an explicit local demo.
 */
export const modelProvider: ModelProvider = selectedProvider === "mock"
  ? new MockProvider()
  : new HttpProvider();
