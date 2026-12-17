import type { ReactNode } from 'react';

interface StatCardProps {
  title: string;
  value: string;
  subtitle: string;
  icon: ReactNode;
}

export const StatCard = ({ title, value, subtitle, icon }: StatCardProps) => (
  <div className="card-surface group relative overflow-hidden p-5 transition duration-200 hover:-translate-y-1 hover:shadow-xl">
    <div className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-blue-500 via-cyan-400 to-emerald-400" />
    <div className="flex items-start justify-between gap-3">
      <div>
        <p className="text-sm text-slate-500 dark:text-slate-400">{title}</p>
        <div className="mt-3 text-3xl font-semibold text-slate-900 dark:text-white">{value}</div>
      </div>
      <div className="rounded-xl bg-blue-500/10 p-2 text-blue-500 dark:bg-blue-500/20">{icon}</div>
    </div>
    <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">{subtitle}</p>
  </div>
);
