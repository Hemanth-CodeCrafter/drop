import type {Task} from '../api/types';
export function formatTitle(t:Pick<Task,'task_prefix'|'task_seq'|'title_body'>){return t.task_prefix!==null&&t.task_seq!==null?`${t.task_prefix}-${String(t.task_seq).padStart(2,'0')} ${t.title_body}`:t.title_body}
