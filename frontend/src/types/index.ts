export type Role = 'admin' | 'member'

export interface User {
  id: number
  username: string
  display_name: string
  role: Role
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export type FileType = 'PDF' | 'DOCX' | 'XLSX' | 'TXT' | 'MD' | 'CSV'
export type Visibility = 'PRIVATE' | 'SHARED' | 'ALL'
export type DocumentStatus =
  'UPLOADED' | 'QUEUED' | 'PARSING' | 'CHUNKING' | 'EMBEDDING' | 'READY' | 'FAILED' | 'DELETING'

export interface Person {
  id: number
  display_name: string
}

export interface DirectoryPerson extends Person {
  username: string
}

export interface LibraryDocument {
  id: number
  title: string
  original_filename: string
  file_type: FileType
  file_size_bytes: number
  visibility: Visibility
  status: DocumentStatus
  progress: number
  page_count: number | null
  sheet_count: number | null
  chunk_count: number
  token_count: number
  used_ocr: boolean
  embedding_model: string | null
  chunking_version: string | null
  error_code: string | null
  error_message: string | null
  timings: Record<string, number> | null
  created_at: string
  updated_at: string
  ready_at: string | null
  owner: Person
  is_owner: boolean
  shared_with: Person[] | null
}

export interface RejectedUpload {
  filename: string
  code: string
  message: string
  document_id: number | null
}

export interface UploadResult {
  accepted: { document_id: number; title: string; status: DocumentStatus }[]
  rejected: RejectedUpload[]
}

export interface Chunk {
  id: number
  chunk_index: number
  content_type: 'TEXT' | 'TABLE' | 'SHEET_ROWS' | 'SHEET_SUMMARY'
  text: string
  token_count: number
  page_start: number | null
  location_label: string
}
