import React, { useState } from 'react';
import { Download, FilePlus2, Loader2, Trash2 } from 'lucide-react';
import { apiClient } from '../../services/apiClient';
import { PropertyDocument } from '../../types/crm';
import {
  DOCUMENT_ACCEPT_STRING,
  formatDate,
  validateDocumentFile,
} from '../../utils/formatters';
import { Modal } from './UIPrimitives';

interface EntityDocumentsCardProps {
  entityType: 'Property' | 'Seller';
  entityId: string;
  title: string;
  modalTitle: string;
  categoryLabel?: string;
  docTypes: string[];
  emptyMessage: string;
  submitLabel?: string;
  documents: PropertyDocument[];
  canManage: boolean;
  onRefresh: () => Promise<void>;
  notify: (msg: string, type?: 'success' | 'error' | 'info') => void;
  className?: string;
}

export const EntityDocumentsCard: React.FC<EntityDocumentsCardProps> = ({
  entityType,
  entityId,
  title,
  modalTitle,
  categoryLabel = 'Document Type',
  docTypes,
  emptyMessage,
  submitLabel = 'Upload Document',
  documents,
  canManage,
  onRefresh,
  notify,
  className = '',
}) => {
  const [modalOpen, setModalOpen] = useState(false);
  const [docFile, setDocFile] = useState<File | null>(null);
  const [docName, setDocName] = useState('');
  const [docType, setDocType] = useState(docTypes[0] || 'Other');
  const [docNotes, setDocNotes] = useState('');
  const [uploading, setUploading] = useState(false);
  const [busyDocId, setBusyDocId] = useState<string | null>(null);

  const resetForm = () => {
    setDocFile(null);
    setDocName('');
    setDocType(docTypes[0] || 'Other');
    setDocNotes('');
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const err = validateDocumentFile(file);
    if (err) {
      notify(err, 'error');
      e.target.value = '';
      setDocFile(null);
      return;
    }
    setDocFile(file);
    if (!docName.trim()) {
      setDocName(file.name);
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!docFile) {
      notify('Please select a document file to upload.', 'error');
      return;
    }
    const validationErr = validateDocumentFile(docFile);
    if (validationErr) {
      notify(validationErr, 'error');
      return;
    }

    setUploading(true);
    try {
      await apiClient.uploadDocument({
        entity_type: entityType,
        entity_id: entityId,
        doc_type: docType,
        display_name: docName.trim() || docFile.name,
        notes: docNotes.trim() || undefined,
        file: docFile,
      });
      await onRefresh();
      notify('Document uploaded securely', 'success');
      resetForm();
      setModalOpen(false);
    } catch (err: any) {
      notify(err.message || 'Failed to upload document', 'error');
    } finally {
      setUploading(false);
    }
  };

  const handleDownload = async (doc: PropertyDocument) => {
    setBusyDocId(doc.id);
    try {
      const targetUrl = doc.downloadUrl || `/api/documents/${doc.id}/download`;
      await apiClient.downloadAuthenticatedFile(targetUrl, doc.displayName || doc.name);
    } catch (err: any) {
      notify(err.message || 'Failed to download document', 'error');
    } finally {
      setBusyDocId(null);
    }
  };

  const handleDelete = async (doc: PropertyDocument) => {
    setBusyDocId(doc.id);
    try {
      await apiClient.deleteDocument(doc.id);
      await onRefresh();
      notify('Document removed', 'success');
    } catch (err: any) {
      notify(err.message || 'Failed to remove document', 'error');
    } finally {
      setBusyDocId(null);
    }
  };

  return (
    <>
      <div className={`bg-[#FFFFFF] border border-[#E5E4DA] rounded-2xl p-5 space-y-3 ${className}`}>
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[#20251F]">
            {title} ({documents.length})
          </h2>
          {canManage && (
            <button
              type="button"
              onClick={() => setModalOpen(true)}
              className="text-xs font-medium text-[#064E3B] hover:underline flex items-center gap-1 cursor-pointer"
            >
              <FilePlus2 className="w-3.5 h-3.5" />
              Add Doc
            </button>
          )}
        </div>

        {!canManage ? (
          <p className="text-xs text-[#77796F] py-3">
            Private documents are restricted to administrators and assigned advisors.
          </p>
        ) : documents.length === 0 ? (
          <p className="text-xs text-[#77796F] py-3">{emptyMessage}</p>
        ) : (
          <div className="divide-y divide-[#E5E4DA]">
            {documents.map((d) => {
              const label = d.displayName || d.name;
              const isBusy = busyDocId === d.id;
              return (
                <div
                  key={d.id}
                  className="py-2.5 flex items-center justify-between gap-2 text-xs"
                >
                  <div className="min-w-0">
                    <p className="font-medium text-[#20251F] truncate" title={label}>
                      {label}
                    </p>
                    <p className="text-[11px] text-[#77796F]">
                      {d.docType} · {d.fileSize || '—'} · {formatDate(d.uploadedAt)}
                    </p>
                    {d.notes && (
                      <p className="text-[11px] text-[#56594F] truncate mt-0.5">{d.notes}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-2.5 shrink-0">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleDownload(d)}
                      className="text-[11px] font-medium text-[#064E3B] hover:underline flex items-center gap-1 cursor-pointer disabled:opacity-50"
                    >
                      {isBusy ? (
                        <Loader2 className="w-3 h-3 animate-spin" />
                      ) : (
                        <Download className="w-3 h-3" />
                      )}
                      View
                    </button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => handleDelete(d)}
                      className="text-[11px] text-[#C96C60] hover:underline flex items-center gap-1 cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 className="w-3 h-3" />
                      Remove
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <Modal
        open={modalOpen}
        onClose={() => {
          if (!uploading) {
            resetForm();
            setModalOpen(false);
          }
        }}
        title={modalTitle}
        maxWidthClass="max-w-md"
      >
        <form onSubmit={handleUpload} className="space-y-4">
          <div>
            <label className="block text-xs font-medium mb-1">
              Document File * (PDF, DOC, DOCX, JPG, PNG, WEBP — max 5 MB)
            </label>
            <input
              type="file"
              accept={DOCUMENT_ACCEPT_STRING}
              required
              disabled={uploading}
              onChange={handleFileChange}
              className="w-full text-xs border border-[#E5E4DA] rounded-lg p-2 bg-[#F8F7F2]"
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Document Name *</label>
            <input
              type="text"
              required
              disabled={uploading}
              value={docName}
              onChange={(e) => setDocName(e.target.value)}
              placeholder="e.g. Encumbrance_Certificate_2026.pdf"
              className="w-full h-9 px-3 text-xs border border-[#E5E4DA] rounded-lg"
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">{categoryLabel}</label>
            <select
              value={docType}
              disabled={uploading}
              onChange={(e) => setDocType(e.target.value)}
              className="w-full h-9 px-2.5 text-xs border border-[#E5E4DA] rounded-lg"
            >
              {docTypes.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Notes (optional)</label>
            <input
              type="text"
              disabled={uploading}
              value={docNotes}
              onChange={(e) => setDocNotes(e.target.value)}
              placeholder="e.g. Verified original copy"
              className="w-full h-9 px-3 text-xs border border-[#E5E4DA] rounded-lg"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              disabled={uploading}
              onClick={() => {
                resetForm();
                setModalOpen(false);
              }}
              className="px-4 py-2 text-xs rounded-lg border border-[#E5E4DA] cursor-pointer disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={uploading}
              className="px-4 py-2 text-xs font-medium rounded-lg bg-[#064E3B] text-[#FFFFFF] cursor-pointer disabled:opacity-50 flex items-center gap-1.5"
            >
              {uploading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              {uploading ? 'Uploading...' : submitLabel}
            </button>
          </div>
        </form>
      </Modal>
    </>
  );
};
