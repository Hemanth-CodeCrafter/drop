import type {ReactNode} from 'react';
import {ApiError} from '../api/client';
export function Panel({children}:{children:ReactNode}){return <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">{children}</section>}
export function Notice({children}:{children:ReactNode}){return <p role="status" className="rounded-lg bg-slate-100 p-3 text-sm text-slate-700">{children}</p>}
export function Failure({error,retry}:{error:unknown;retry?:()=>void}){return <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-900"><p>{error instanceof ApiError?error.message:'Unable to load. Check your connection.'}</p>{retry&&<button className="secondary mt-2" onClick={retry}>Retry</button>}</div>}
