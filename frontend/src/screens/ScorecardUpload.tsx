// Scorecard mode UPLOAD page (#/upload): only the upload step. When the analysis finishes it opens the Scorecard page.
import { PageHead } from "../components/States";
import { navigate, paths } from "../lib/router";
import { invalidateRuns } from "../lib/useRuns";
import { UploadPanel } from "./scorecard/UploadPanel";

export function ScorecardUpload() {
  return (
    <div className="stack sc-home">
      <PageHead title="Upload data" sub="Add your files here. When the analysis finishes you are taken to the Scorecard." />
      <UploadPanel
        hasRun={false}
        onDone={(id) => {
          invalidateRuns();
          navigate(paths.home(id));
        }}
      />
    </div>
  );
}
