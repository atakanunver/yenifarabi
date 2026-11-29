import React from 'react';
import { motion } from 'framer-motion';
import { Ikon } from './Ikon';
import { YAY } from './Kart';
import type { DogumGunuOgrenci } from '../tipler';

interface Props {
  liste: DogumGunuOgrenci[];
}

function kalanEtiketi(kalan: number): string {
  if (kalan === 0) return 'Bugün';
  if (kalan === 1) return 'Yarın';
  return `${kalan} gün`;
}

export const DogumGunleriSeridi: React.FC<Props> = ({ liste }) => {
  if (!liste || liste.length === 0) return null;

  const bugunVar = liste.some((k) => k.kalan_gun === 0);
  const vurgu = bugunVar ? '#FBBF24' : '#F472B6';

  return (
    <motion.section
      aria-label="Yaklaşan öğrenci doğum günleri"
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ opacity: { duration: 0.35, ease: [0.22, 1, 0.36, 1] }, y: YAY }}
      className="flex flex-wrap items-center justify-between gap-3 rounded-[20px] border border-white/15 bg-white/[0.03] px-4 py-2.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)]"
    >
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <span
          className="inline-flex items-center gap-2 pr-1 text-[13px] font-medium text-white/85"
        >
          <span
            className="grid h-7 w-7 shrink-0 place-items-center rounded-full"
            style={{ background: `${vurgu}26`, color: vurgu, boxShadow: `0 0 12px ${vurgu}40` }}
          >
            <Ikon ad="pasta" className="h-3.5 w-3.5" />
          </span>
          <span>{bugunVar ? 'Doğum günü' : 'Yaklaşan doğum günleri'}</span>
        </span>

        {liste.map((k, idx) => {
          const bugun = k.kalan_gun === 0;
          const yarin = k.kalan_gun === 1;
          const sinifEk = k.sinif ? ` (${k.sinif})` : '';
          const tarihEk = bugun ? '' : ` · ${k.tarih_kisa}`;
          return (
            <span
              key={`${k.ad_soyad}-${k.tarih_kisa}-${idx}`}
              className={
                bugun
                  ? 'inline-flex items-center gap-1.5 rounded-full border border-amber-300/45 bg-amber-400/15 px-3 py-1 text-[12.5px] font-medium text-amber-100 shadow-[0_0_12px_rgba(251,191,36,0.2)]'
                  : yarin
                    ? 'inline-flex items-center gap-1.5 rounded-full border border-pink-300/35 bg-pink-400/10 px-3 py-1 text-[12.5px] font-medium text-pink-100/95'
                    : 'inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.07] px-3 py-1 text-[12.5px] text-white/85'
              }
            >
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full"
                style={{
                  background: bugun ? '#FBBF24' : yarin ? '#F472B6' : 'rgba(255,255,255,0.55)',
                  boxShadow: bugun ? '0 0 8px #FBBF24' : yarin ? '0 0 8px #F472B6' : undefined,
                }}
              />
              <span className={bugun ? 'font-semibold text-amber-200' : 'text-white/65'}>
                {kalanEtiketi(k.kalan_gun)}
              </span>
              <span className="font-medium text-white">{k.ad_soyad}{sinifEk}</span>
              {tarihEk && <span className="text-white/55">{tarihEk}</span>}
            </span>
          );
        })}
      </div>

      <a
        href="/dogum"
        target="_blank"
        rel="noopener"
        className="shrink-0 text-[12px] font-medium text-white/60 transition-colors hover:text-white"
      >
        Tümü →
      </a>
    </motion.section>
  );
};
