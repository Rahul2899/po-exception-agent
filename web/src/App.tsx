import { lazy, Suspense } from "react";
import { Navigate, Route, Routes, useParams } from "react-router-dom";
import { Shell } from "@/components/Shell";
import { NotFound, PageSkeleton } from "@/components/ui";
import { DocumentPage } from "@/features/document/DocumentPage";
import InboxPage from "@/features/inbox/InboxPage";
import OverviewPage from "@/features/overview/OverviewPage";
const UploadPage = lazy(() => import("@/features/upload/UploadPage"));
const OrdersPage = lazy(() => import("@/features/orders/OrdersPage"));
const OrderPage = lazy(() => import("@/features/orders/OrderPage"));
const QualityPage = lazy(() => import("@/features/quality/QualityPage"));
const VideoPage = lazy(() => import("@/features/video/VideoPage"));
/** Old case links (/cases/:id, /c/:id) become a document search for that case. */
const ToSearch = () => <Navigate to={`/documents?q=${encodeURIComponent(useParams().id ?? "")}`} replace />;
/** Old document links (/d/:id) open under All documents. */
const ToDocument = () => <Navigate to={`/documents/d/${encodeURIComponent(useParams().id ?? "")}`} replace />;
const OLD_TO_QUALITY = ["/results/*", "/evaluation", "/learning", "/health", "/how", "/about"];
export default function App() {
  return (
    <Shell>
      <Suspense fallback={<PageSkeleton />}>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/review" element={<InboxPage key="review" mode="review" />}>
            <Route path="d/:id" element={<DocumentPage />} />
          </Route>
          <Route path="/documents" element={<InboxPage key="all" mode="all" />}>
            <Route path="d/:id" element={<DocumentPage />} />
          </Route>
          <Route path="/d/:id" element={<ToDocument />} />
          <Route path="/upload" element={<UploadPage />} />
          <Route path="/upload/:id" element={<UploadPage />} />
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/orders/:po" element={<OrderPage />} />
          <Route path="/quality" element={<QualityPage />} />
          <Route path="/video" element={<VideoPage />} />
          <Route path="/cases" element={<Navigate to="/documents" replace />} />
          <Route path="/cases/:id" element={<ToSearch />} />
          <Route path="/c/:id" element={<ToSearch />} />
          <Route path="/intake" element={<Navigate to="/upload" replace />} />
          {OLD_TO_QUALITY.map((p) => <Route key={p} path={p} element={<Navigate to="/quality" replace />} />)}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </Suspense>
    </Shell>
  );
}
