// What a query parameter may look like. One that does not is refused.
export const JOB_ID_PATTERN = /^jb_[0-9a-f]{12}$/;
export const COMMIT = /^[0-9a-f]{40}$/;
export const DIGITS = /^[0-9]{1,15}$/;
export const STATUS_LIST = /^[a-z_]{1,40}(,[a-z_]{1,40}){0,20}$/;
export const MACHINE_NAME = /^[A-Za-z0-9._-]{1,64}$/;
export const FLAG = /^1$/;
// Parts of a path, as the service takes them (queue_service/links.py).
export const SOURCE_ID = '[a-z][a-z0-9-]{1,40}';
export const TASK_REF = '[A-Za-z0-9][A-Za-z0-9._-]{0,80}';
export const REPO = /^(?!.*\.\.)[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
