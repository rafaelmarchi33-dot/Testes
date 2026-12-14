export function Brand({ compact }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <img src="/icon.svg" alt="" className="h-8 w-8" />
      {!compact && (
        <div className="leading-tight">
          <div className="text-sm font-bold tracking-wide">MIND2MATTER</div>
          <div className="text-[10px] font-medium uppercase tracking-[0.2em] text-accent-2">3D Print Farm OS</div>
        </div>
      )}
    </div>
  );
}
