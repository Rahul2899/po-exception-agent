import type {
  Activity,
  ApiStatus,
  CreateOrderRequest,
  DocumentDetail,
  DocumentSummary,
  OrderDetail,
  OrderSummary,
  Overview,
  Quality,
  Sample,
  SearchHit,
  Status,
} from "../src/api/types";

export type {
  Activity,
  ApiStatus,
  CreateOrderRequest,
  DocumentDetail,
  DocumentSummary,
  OrderDetail,
  OrderSummary,
  Overview,
  Quality,
  Sample,
  SearchHit,
  Status,
};

export interface RateLimitResult {
  success: boolean;
}

export interface RateLimiter {
  limit(options: { key: string }): Promise<RateLimitResult>;
}

export interface WorkerEnv {
  ASSETS: Fetcher;
  DB: D1Database;
  RL_API: RateLimiter;
  RL_WRITE: RateLimiter;
  RL_UPLOAD: RateLimiter;
  OPENROUTER_API_KEY?: string;
  SESSION_SECRET?: string;
  OPENROUTER_MODEL?: string;
  APP_ENV?: string;
}

export interface SeedSampleEntry {
  meta: Sample;
  result: DocumentDetail;
}

export interface SeedBundle {
  version: string;
  documents: DocumentDetail[];
  orders: OrderDetail[];
  samples: SeedSampleEntry[];
  quality: Quality;
  eval_report_md: string;
  unseen_report_md: string;
}
