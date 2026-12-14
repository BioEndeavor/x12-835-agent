/** The standing warning. Shown before anything else, always. */
export default function Banner() {
  return (
    <div className="banner">
      <strong>Demo only</strong> — do not upload real patient data. Files are held in memory
      and never written to disk.
    </div>
  );
}
