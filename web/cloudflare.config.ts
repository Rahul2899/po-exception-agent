import { bindings, defineConfig } from "cf/config";

export default defineConfig({
  worker: {
    name: "plumbline",
    entrypoint: "./worker/index.ts",
    compatibilityDate: "2026-11-27",
    workersDev: true,
    assets: {
      notFoundHandling: "single-page-application",
      runWorkerFirst: ["/api/*"],
    },
    observability: {
      enabled: true,
      logs: {
        enabled: true,
        invocationLogs: true,
      },
      traces: {
        enabled: true,
      },
    },
    env: {
      ASSETS: bindings.assets(),
      DB: bindings.d1({
        id: "c6c2cd3f-b050-4e14-8d5d-e1a7df525378",
        name: "plumbline-db",
      }),
      RL_API: bindings.rateLimit({
        namespace: "1001",
        simple: { limit: 150, period: 60 },
      }),
      RL_WRITE: bindings.rateLimit({
        namespace: "1002",
        simple: { limit: 40, period: 60 },
      }),
      RL_UPLOAD: bindings.rateLimit({
        namespace: "1003",
        simple: { limit: 15, period: 60 },
      }),
      OPENROUTER_MODEL: bindings.text("baidu/ernie-5.5-flash-preview:free"),
      APP_ENV: bindings.text("production"),
      OPENROUTER_API_KEY: bindings.secret(),
      SESSION_SECRET: bindings.secret(),
    },
  },
});
