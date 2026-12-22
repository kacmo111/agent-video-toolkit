/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_MODEL_PROVIDER?: string;
  readonly VITE_PROVIDER?: string;
  readonly VITE_API_BASE_URL?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
