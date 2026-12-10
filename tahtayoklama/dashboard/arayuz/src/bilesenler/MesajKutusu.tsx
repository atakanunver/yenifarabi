import React, { useEffect, useRef, useState } from 'react';

interface MesajKutusuProps {
  sinif: string;
  onGonder: (mesaj: string) => Promise<boolean>;
  onKapat: () => void;
}

const MAKS = 300; // duyuru.MESAJ_MAKS ile aynı

// Sınıf göstergesine sağ tık → hızlı mesaj: tahtada sarı, 15 sn, ding.
export const MesajKutusu: React.FC<MesajKutusuProps> = ({ sinif, onGonder, onKapat }) => {
  const [metin, setMetin] = useState('');
  const [gonderiliyor, setGonderiliyor] = useState(false);
  const alan = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { alan.current?.focus(); }, []);

  const gonder = async () => {
    if (!metin.trim() || gonderiliyor) return;
    setGonderiliyor(true);
    const tamam = await onGonder(metin.trim());
    setGonderiliyor(false);
    if (tamam) onKapat();
  };

  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/55 p-4" onMouseDown={(e) => { if (e.target === e.currentTarget) onKapat(); }}>
      <div role="dialog" aria-modal="true" aria-label={`${sinif} tahtasına mesaj`}
           className="w-full max-w-md rounded-[24px] border border-white/20 bg-[rgba(20,25,44,0.96)] p-5 shadow-2xl"
           onKeyDown={(e) => {
             if (e.key === 'Escape') onKapat();
             if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void gonder(); }
           }}>
        <h3 className="m-0 mb-1 text-[16px] font-semibold text-white">{sinif} tahtasına mesaj</h3>
        <p className="m-0 mb-3 text-[12.5px] text-white/50">Tahtada sarı kutuda 15 saniye görünür, ding sesi çalar.</p>
        <textarea ref={alan} value={metin} maxLength={MAKS} rows={3} onChange={(e) => setMetin(e.target.value)}
                  placeholder="Mesajınızı yazın…"
                  className="w-full resize-none rounded-[14px] border border-white/15 bg-white/[0.06] px-3 py-2 text-[14px] text-white placeholder:text-white/35 focus:border-amber-300/60 focus:outline-none" />
        <div className="mt-3 flex items-center justify-between gap-3">
          <span className="text-[12px] text-white/40">{metin.length}/{MAKS} · Ctrl+Enter</span>
          <div className="flex gap-2">
            <button type="button" onClick={onKapat}
                    className="h-9 rounded-full border border-white/15 bg-white/[0.06] px-4 text-[13px] text-white/80 transition-colors hover:bg-white/[0.12]">Vazgeç</button>
            <button type="button" onClick={() => { void gonder(); }} disabled={!metin.trim() || gonderiliyor}
                    className="h-9 rounded-full border border-amber-300/50 bg-amber-400/25 px-4 text-[13px] font-medium text-amber-50 transition-colors hover:bg-amber-400/35 disabled:opacity-40">
              {gonderiliyor ? 'Gönderiliyor…' : 'Gönder'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
