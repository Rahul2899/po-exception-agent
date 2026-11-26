import { ArrowLeft, VideoOff } from "lucide-react";
import { Link } from "react-router-dom";
import { Empty, PageSkeleton } from "@/components/ui";
import { Player } from "./Player";
import { useVideoFiles } from "./useVideoFiles";
/** The captioned demo video, linked from Quality. */
export default function VideoPage() {
  const found = useVideoFiles();
  if (!found) return <PageSkeleton />;
  return (
    <div className="thin-scroll h-full overflow-y-auto">
      <div className="mx-auto max-w-[60rem] px-4 py-5 sm:px-6">
        <Link to="/quality" className="inline-flex items-center gap-1 text-xs text-muted hover:text-ink"><ArrowLeft className="size-3.5" />Quality</Link>
        <h1 className="mb-4 mt-2 text-lg">Purchasing walkthrough</h1>
        {found["plumbline-demo.en.mp4"]
          ? <Player poster={found["poster.jpg"]} />
          : <Empty icon={<VideoOff />} title="The video is not here yet">Put plumbline-demo.en.mp4 in web/public/video.</Empty>}
      </div>
    </div>
  );
}
