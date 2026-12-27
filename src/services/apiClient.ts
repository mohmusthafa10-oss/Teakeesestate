import {
  ActivityLog,
  CRMDatabase,
  Deal,
  FollowUp,
  Investment,
  Lead,
  Property,
  PropertyMatch,
  RentalBooking,
  Seller,
  SellerAdvance,
  SiteVisit,
  User,
} from '../types/crm';

function resolveApiBase(): string {
  const envBase = (
    import.meta.env.VITE_API_BASE_URL ??
    import.meta.env.VITE_API_URL ??
    ''
  ).trim();

  if (envBase) {
    // Strip trailing slashes and any trailing '/api' segment so endpoints starting with '/api/...' do not duplicate
    return envBase.replace(/\/+$/, '').replace(/\/api\/?$/, '');
  }

  // If no environment variable is provided, check if running in a local browser context
  if (typeof window !== 'undefined') {
    const host = window.location.hostname;
    const isLocal = host === 'localhost' || host === '127.0.0.1' || host === '[::1]' || host === '0.0.0.0';
    if (isLocal) {
      // Direct call to local FastAPI backend; falls back to Vite proxy if port 8000 is on same origin
      return 'http://127.0.0.1:8000';
    }
  }

  return '';
}

const API_BASE = resolveApiBase();
const TOKEN_KEY = 'crm_access_token';
const REFRESH_KEY = 'crm_refresh_token';

/**
 * Resolve backend media URLs (e.g. /uploads/<key>, /api/uploads/...) against API_BASE.
 * Never embeds auth tokens into URLs (prevents browser history, Referer, and server log leaks).
 */
export function resolveMediaUrl(rawUrl?: string | null): string {
  if (!rawUrl) return '';
  const trimmed = rawUrl.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('data:') || trimmed.startsWith('blob:') || /^https?:\/\//i.test(trimmed)) {
    return trimmed;
  }
  const isBackendUpload =
    trimmed.startsWith('/uploads/') ||
    trimmed.startsWith('/api/uploads/') ||
    trimmed.startsWith('/api/documents/');
  if (!isBackendUpload) {
    return trimmed;
  }
  return `${API_BASE}${trimmed}`;
}

export function isBackendMediaUrl(rawUrl?: string | null): boolean {
  if (!rawUrl) return false;
  const trimmed = rawUrl.trim();
  return (
    trimmed.startsWith('/uploads/') ||
    trimmed.startsWith('/api/uploads/') ||
    trimmed.startsWith('/api/documents/') ||
    (!!API_BASE &&
      (trimmed.startsWith(`${API_BASE}/uploads/`) ||
        trimmed.startsWith(`${API_BASE}/api/uploads/`) ||
        trimmed.startsWith(`${API_BASE}/api/documents/`)))
  );
}

class ApiClient {
  private getHeaders(contentType: boolean = true): HeadersInit {
    const headers: Record<string, string> = {};
    if (contentType) {
      headers['Content-Type'] = 'application/json';
    }
    const token = localStorage.getItem(TOKEN_KEY);
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
    return headers;
  }

  private async request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
    const url = `${API_BASE}${endpoint}`;
    const headers = { ...this.getHeaders(!(options.body instanceof FormData)), ...(options.headers as Record<string, string>) };
    
    let res = await fetch(url, { ...options, headers });

    if (res.status === 401 && localStorage.getItem(REFRESH_KEY)) {
      // Attempt token refresh
      const refreshed = await this.refreshToken();
      if (refreshed) {
        const retryHeaders = {
          ...this.getHeaders(!(options.body instanceof FormData)),
          ...(options.headers as Record<string, string>),
          Authorization: `Bearer ${localStorage.getItem(TOKEN_KEY)}`,
        };
        res = await fetch(url, { ...options, headers: retryHeaders });
      }
    }

    if (!res.ok) {
      let errorMsg = `API Error ${res.status}: ${res.statusText}`;
      try {
        const errJson = await res.json();
        if (errJson.detail) {
          errorMsg = typeof errJson.detail === 'string' ? errJson.detail : JSON.stringify(errJson.detail);
        }
      } catch {}
      const err: any = new Error(errorMsg);
      err.status = res.status;
      throw err;
    }

    if (res.status === 204) {
      return {} as T;
    }

    return (await res.json()) as T;
  }

  // ==================== AUTH ====================
  async login(username: string, password: string):Promise<{ access_token: string; refresh_token: string; user: User }> {
    const formData = new URLSearchParams();
    formData.append('username', username);
    formData.append('password', password);

    let res: Response;
    try {
      res = await fetch(`${API_BASE}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: formData.toString(),
      });
    } catch {
      const targetUrl = `${API_BASE || (typeof window !== 'undefined' ? window.location.origin : '')}/api/auth/login`;
      throw new Error(`Unable to reach authentication server at ${targetUrl}. Please ensure the backend is running.`);
    }

    if (!res.ok) {
      if (res.status === 404) {
        throw new Error(`Authentication endpoint not found (HTTP 404). Check API base URL configuration (${API_BASE || 'relative'}).`);
      }
      const err = await res.json().catch(() => ({ detail: 'Login failed' }));
      throw new Error(err.detail || 'Invalid credentials or inactive account.');
    }

    const data = await res.json();
    localStorage.setItem(TOKEN_KEY, data.access_token);
    localStorage.setItem(REFRESH_KEY, data.refresh_token);
    return data;
  }

  async refreshToken(): Promise<boolean> {
    const refresh = localStorage.getItem(REFRESH_KEY);
    if (!refresh) return false;

    try {
      const res = await fetch(`${API_BASE}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: refresh }),
      });
      if (!res.ok) {
        this.logout();
        return false;
      }
      const data = await res.json();
      localStorage.setItem(TOKEN_KEY, data.access_token);
      return true;
    } catch {
      this.logout();
      return false;
    }
  }

  logout(): void {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_KEY);
  }

  async getMe(): Promise<User> {
    return this.request<User>('/api/auth/me');
  }

  async updateProfile(data: { name?: string; phone?: string; designation?: string; password?: string }): Promise<User> {
    return this.request<User>('/api/auth/profile', {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  // ==================== DASHBOARD ====================
  async getDashboardSummary(): Promise<any> {
    return this.request('/api/dashboard/summary');
  }

  async getRecentActivities(): Promise<ActivityLog[]> {
    return this.request<ActivityLog[]>('/api/dashboard/activities');
  }

  // ==================== SELLERS ====================
  async getSellers(params: { page?: number; page_size?: number; search?: string } = {}): Promise<{ items: Seller[]; total: number }> {
    const query = new URLSearchParams();
    if (params.page) query.append('page', params.page.toString());
    if (params.page_size) query.append('page_size', params.page_size.toString());
    if (params.search) query.append('search', params.search);
    return this.request<{ items: Seller[]; total: number }>(`/api/sellers?${query.toString()}`);
  }

  async getSeller(id: string): Promise<Seller> {
    return this.request<Seller>(`/api/sellers/${id}`);
  }

  async getSellerProperties(id: string): Promise<Property[]> {
    return this.request<Property[]>(`/api/sellers/${id}/properties`);
  }

  async createSeller(data: any): Promise<Seller> {
    return this.request<Seller>('/api/sellers', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateSeller(id: string, data: any): Promise<Seller> {
    return this.request<Seller>(`/api/sellers/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteSeller(id: string): Promise<any> {
    return this.request(`/api/sellers/${id}`, {
      method: 'DELETE',
    });
  }

  // ==================== PROPERTIES ====================
  async getProperties(params: Record<string, any> = {}): Promise<{ items: Property[]; total: number }> {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        query.append(k, v.toString());
      }
    });
    return this.request<{ items: Property[]; total: number }>(`/api/properties?${query.toString()}`);
  }

  async getProperty(id: string): Promise<Property> {
    return this.request<Property>(`/api/properties/${id}`);
  }

  async getMapProperties(filters: Record<string, any> = {}): Promise<Property[]> {
    const query = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v) query.append(k, v.toString());
    });
    return this.request<Property[]>(`/api/properties/map?${query.toString()}`);
  }

  async createProperty(data: any): Promise<Property> {
    return this.request<Property>('/api/properties', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateProperty(id: string, data: any): Promise<Property> {
    return this.request<Property>(`/api/properties/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteProperty(id: string): Promise<any> {
    return this.request(`/api/properties/${id}`, {
      method: 'DELETE',
    });
  }

  async fetchMediaBlobUrl(rawUrl: string): Promise<string | null> {
    const resolved = resolveMediaUrl(rawUrl);
    if (!resolved) return null;
    if (!isBackendMediaUrl(resolved)) return resolved;
    const doFetch = async () => {
      const headers: Record<string, string> = {};
      const token = localStorage.getItem(TOKEN_KEY);
      if (token) headers['Authorization'] = `Bearer ${token}`;
      return fetch(resolved, { headers });
    };
    let res = await doFetch();
    if (res.status === 401 && localStorage.getItem(REFRESH_KEY)) {
      const refreshed = await this.refreshToken();
      if (refreshed) {
        res = await doFetch();
      }
    }
    if (!res.ok) return null;
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  }

  async uploadFile(
    file: File,
    isPrivate: boolean = false
  ): Promise<{ filename: string; storage_key: string; size: number; mime: string; private: boolean; url: string }> {
    const formData = new FormData();
    formData.append('file', file);
    return this.request(`/api/uploads?private=${isPrivate ? 'true' : 'false'}`, {
      method: 'POST',
      body: formData,
    });
  }

  async addPropertyMedia(id: string, data: { url: string; caption?: string; is_primary?: boolean; media_type?: string; mime_type?: string }): Promise<any> {
    return this.request(`/api/properties/${id}/media`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async deletePropertyMedia(propertyId: string, mediaId: string): Promise<any> {
    return this.request(`/api/properties/${propertyId}/media/${mediaId}`, {
      method: 'DELETE',
    });
  }

  // ==================== DOCUMENTS ====================
  async getDocuments(params: { entity_type?: string; entity_id?: string } = {}): Promise<any[]> {
    const query = new URLSearchParams();
    if (params.entity_type) query.append('entity_type', params.entity_type);
    if (params.entity_id) query.append('entity_id', params.entity_id);
    const qs = query.toString();
    return this.request<any[]>(`/api/documents${qs ? `?${qs}` : ''}`);
  }

  async uploadDocument(payload: {
    entity_type: 'Property' | 'Seller';
    entity_id: string;
    doc_type: string;
    display_name?: string;
    notes?: string;
    file: File;
  }): Promise<any> {
    const formData = new FormData();
    formData.append('entity_type', payload.entity_type);
    formData.append('entity_id', payload.entity_id);
    formData.append('doc_type', payload.doc_type);
    if (payload.display_name) formData.append('display_name', payload.display_name);
    if (payload.notes) formData.append('notes', payload.notes);
    formData.append('file', payload.file);
    return this.request('/api/documents', {
      method: 'POST',
      body: formData,
    });
  }

  async deleteDocument(docId: string): Promise<any> {
    return this.request(`/api/documents/${docId}`, {
      method: 'DELETE',
    });
  }

  async downloadAuthenticatedFile(rawUrl: string, filename?: string): Promise<void> {
    const blobUrl = await this.fetchMediaBlobUrl(rawUrl);
    if (!blobUrl) {
      throw new Error('Unable to access private document (unauthorized or missing)');
    }
    try {
      const link = document.createElement('a');
      link.href = blobUrl;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      if (filename) {
        link.download = filename;
      }
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    } finally {
      window.setTimeout(() => {
        if (blobUrl.startsWith('blob:')) {
          URL.revokeObjectURL(blobUrl);
        }
      }, 60_000);
    }
  }

  async getPropertyPriceHistory(id: string): Promise<any[]> {
    return this.request<any[]>(`/api/properties/${id}/history`);
  }

  async getMatchingLeadsForProperty(id: string): Promise<any[]> {
    return this.request<any[]>(`/api/properties/${id}/leads`);
  }

  // ==================== COMBINED REGISTRATION ====================
  async registerSellerAndProperty(payload: any): Promise<{ seller: Seller; property: Property; advance?: SellerAdvance }> {
    return this.request<{ seller: Seller; property: Property; advance?: SellerAdvance }>('/api/registration/seller-property', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  // ==================== LEADS ====================
  async getLeads(params: Record<string, any> = {}): Promise<{ items: Lead[]; total: number }> {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') query.append(k, v.toString());
    });
    return this.request<{ items: Lead[]; total: number }>(`/api/leads?${query.toString()}`);
  }

  async getLead(id: string): Promise<Lead> {
    return this.request<Lead>(`/api/leads/${id}`);
  }

  async createLead(data: any): Promise<Lead> {
    return this.request<Lead>('/api/leads', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateLead(id: string, data: any): Promise<Lead> {
    return this.request<Lead>(`/api/leads/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteLead(id: string): Promise<any> {
    return this.request(`/api/leads/${id}`, {
      method: 'DELETE',
    });
  }

  async getMatchingPropertiesForLead(id: string): Promise<any[]> {
    return this.request<any[]>(`/api/leads/${id}/matches`);
  }

  // ==================== MATCHES ====================
  async getMatches(params: { lead_id?: string; property_id?: string } = {}): Promise<PropertyMatch[]> {
    const query = new URLSearchParams();
    if (params.lead_id) query.append('lead_id', params.lead_id);
    if (params.property_id) query.append('property_id', params.property_id);
    return this.request<PropertyMatch[]>(`/api/matches?${query.toString()}`);
  }

  async createMatch(data: any): Promise<PropertyMatch> {
    return this.request<PropertyMatch>('/api/matches', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateMatch(id: string, data: any): Promise<PropertyMatch> {
    return this.request<PropertyMatch>(`/api/matches/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  // ==================== FOLLOW-UPS ====================
  async getFollowUps(params: { page?: number; page_size?: number; status?: string } = {}): Promise<{ items: FollowUp[]; total: number }> {
    const query = new URLSearchParams();
    if (params.page) query.append('page', params.page.toString());
    if (params.page_size) query.append('page_size', params.page_size.toString());
    if (params.status) query.append('status', params.status);
    return this.request<{ items: FollowUp[]; total: number }>(`/api/followups?${query.toString()}`);
  }

  async createFollowUp(data: any): Promise<FollowUp> {
    return this.request<FollowUp>('/api/followups', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateFollowUp(id: string, data: any): Promise<FollowUp> {
    return this.request<FollowUp>(`/api/followups/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteFollowUp(id: string): Promise<any> {
    return this.request(`/api/followups/${id}`, {
      method: 'DELETE',
    });
  }

  async completeFollowUp(id: string, payload: any): Promise<FollowUp> {
    return this.request<FollowUp>(`/api/followups/${id}/complete`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  // ==================== SITE VISITS ====================
  async getSiteVisits(params: { property_id?: string; lead_id?: string } = {}): Promise<SiteVisit[]> {
    const query = new URLSearchParams();
    if (params.property_id) query.append('property_id', params.property_id);
    if (params.lead_id) query.append('lead_id', params.lead_id);
    return this.request<SiteVisit[]>(`/api/site-visits?${query.toString()}`);
  }

  async createSiteVisit(data: any): Promise<SiteVisit> {
    return this.request<SiteVisit>('/api/site-visits', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateSiteVisit(id: string, data: any): Promise<SiteVisit> {
    return this.request<SiteVisit>(`/api/site-visits/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  // ==================== DEALS ====================
  async getDeals(params: { page?: number; page_size?: number; status?: string } = {}): Promise<{ items: Deal[]; total: number }> {
    const query = new URLSearchParams();
    if (params.page) query.append('page', params.page.toString());
    if (params.page_size) query.append('page_size', params.page_size.toString());
    if (params.status) query.append('status', params.status);
    return this.request<{ items: Deal[]; total: number }>(`/api/deals?${query.toString()}`);
  }

  async createDeal(data: any): Promise<Deal> {
    return this.request<Deal>('/api/deals', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateDeal(id: string, data: any): Promise<Deal> {
    return this.request<Deal>(`/api/deals/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteDeal(id: string): Promise<any> {
    return this.request(`/api/deals/${id}`, {
      method: 'DELETE',
    });
  }

  // ==================== ADVANCES & INVESTMENTS ====================
  async getAdvances(params: { seller_id?: string; property_id?: string } = {}): Promise<SellerAdvance[]> {
    const query = new URLSearchParams();
    if (params.seller_id) query.append('seller_id', params.seller_id);
    if (params.property_id) query.append('property_id', params.property_id);
    return this.request<SellerAdvance[]>(`/api/finance/advances?${query.toString()}`);
  }

  async createAdvance(data: any): Promise<SellerAdvance> {
    return this.request<SellerAdvance>('/api/finance/advances', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateAdvance(id: string, data: any): Promise<SellerAdvance> {
    return this.request<SellerAdvance>(`/api/finance/advances/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async getInvestments(): Promise<Investment[]> {
    return this.request<Investment[]>('/api/finance/investments');
  }

  async createInvestment(data: any): Promise<Investment> {
    return this.request<Investment>('/api/finance/investments', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateInvestment(id: string, data: any): Promise<Investment> {
    return this.request<Investment>(`/api/finance/investments/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteInvestment(id: string): Promise<any> {
    return this.request(`/api/finance/investments/${id}`, {
      method: 'DELETE',
    });
  }

  async getInvestors(): Promise<any[]> {
    return this.request<any[]>('/api/finance/investors');
  }

  async createInvestor(data: { name: string; phone: string; email?: string; notes?: string }): Promise<any> {
    return this.request<any>('/api/finance/investors', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateInvestor(id: string, data: any): Promise<any> {
    return this.request<any>(`/api/finance/investors/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteInvestor(id: string): Promise<any> {
    return this.request(`/api/finance/investors/${id}`, {
      method: 'DELETE',
    });
  }

  async getExpenses(params: { entity_type?: string; entity_id?: string } = {}): Promise<any[]> {
    const query = new URLSearchParams();
    if (params.entity_type) query.append('entity_type', params.entity_type);
    if (params.entity_id) query.append('entity_id', params.entity_id);
    const qs = query.toString();
    return this.request<any[]>(`/api/finance/expenses${qs ? `?${qs}` : ''}`);
  }

  async createExpense(data: { entity_type: string; entity_id: string; category: string; description?: string; amount: number; date: string }): Promise<any> {
    return this.request<any>('/api/finance/expenses', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async deleteExpense(id: string): Promise<any> {
    return this.request(`/api/finance/expenses/${id}`, {
      method: 'DELETE',
    });
  }

  // ==================== RENTALS & TENANTS ====================
  async getTenants(): Promise<any[]> {
    return this.request<any[]>('/api/rentals/tenants');
  }

  async createTenant(data: { name: string; phone: string; email?: string; id_proof?: string; notes?: string }): Promise<any> {
    return this.request<any>('/api/rentals/tenants', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateTenant(id: string, data: any): Promise<any> {
    return this.request<any>(`/api/rentals/tenants/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteTenant(id: string): Promise<any> {
    return this.request(`/api/rentals/tenants/${id}`, {
      method: 'DELETE',
    });
  }
  async getRentals(property_id?: string): Promise<RentalBooking[]> {
    const query = property_id ? `?property_id=${property_id}` : '';
    return this.request<RentalBooking[]>(`/api/rentals${query}`);
  }

  async createRental(data: any): Promise<RentalBooking> {
    return this.request<RentalBooking>('/api/rentals', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateRental(id: string, data: any): Promise<RentalBooking> {
    return this.request<RentalBooking>(`/api/rentals/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteRental(id: string): Promise<any> {
    return this.request(`/api/rentals/${id}`, {
      method: 'DELETE',
    });
  }

  // ==================== REPORTS ====================
  async getPropertyReports(): Promise<any> {
    return this.request('/api/reports/properties');
  }

  async getLeadReports(): Promise<any> {
    return this.request('/api/reports/leads');
  }

  async getSalesReport(): Promise<any> {
    return this.request('/api/reports/sales');
  }

  // ==================== SETTINGS & USERS ====================
  async getSettings(): Promise<any> {
    return this.request('/api/settings');
  }

  async updateSettings(data: any): Promise<any> {
    return this.request('/api/settings', {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async getUsers(): Promise<User[]> {
    return this.request<User[]>('/api/users');
  }

  async createUser(data: any): Promise<User> {
    return this.request<User>('/api/users', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateUser(id: string, data: { name?: string; phone?: string; role?: string; designation?: string; active?: boolean; password?: string }): Promise<User> {
    return this.request<User>(`/api/users/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  // ==================== PROPERTY LIFECYCLE & ASSIGNMENT ====================
  async assignProperty(id: string, agentId: string): Promise<any> {
    return this.request(`/api/properties/${id}/assign`, {
      method: 'PATCH',
      body: JSON.stringify({ assigned_agent_id: agentId }),
    });
  }

  async publishProperty(id: string): Promise<{ detail: string; property_id: string; is_published: boolean }> {
    return this.request(`/api/properties/${id}/publish`, {
      method: 'POST',
    });
  }

  async unpublishProperty(id: string): Promise<{ detail: string; property_id: string; is_published: boolean }> {
    return this.request(`/api/properties/${id}/unpublish`, {
      method: 'POST',
    });
  }

  async getPropertyPublication(id: string): Promise<{ property_id: string; is_published: boolean; published_at?: string; unpublished_at?: string }> {
    return this.request(`/api/properties/${id}/publication`);
  }

  // ==================== PUBLIC ENDPOINTS ====================
  async submitPublicProperty(formData: FormData): Promise<{ reference: string; status: string; message: string }> {
    return this.request('/api/public/property-submissions', {
      method: 'POST',
      body: formData,
    });
  }

  async getPublicProperties(params?: Record<string, any>): Promise<{ items: any[]; total: number; page: number; page_size: number }> {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return this.request(`/api/public/properties${qs}`);
  }

  async getPublicProperty(id: string): Promise<any> {
    return this.request(`/api/public/properties/${id}`);
  }

  async submitPublicEnquiry(propertyId: string, enquiry: { name: string; phone: string; email?: string; message?: string }): Promise<any> {
    return this.request(`/api/public/properties/${propertyId}/enquiry`, {
      method: 'POST',
      body: JSON.stringify(enquiry),
    });
  }

  // ==================== ADMIN SUBMISSIONS ====================
  async getAdminSubmissions(params?: Record<string, any>): Promise<any[]> {
    const qs = params ? '?' + new URLSearchParams(params).toString() : '';
    return this.request(`/api/admin/property-submissions/${qs}`);
  }

  async getAdminSubmission(id: string): Promise<any> {
    return this.request(`/api/admin/property-submissions/${id}`);
  }

  async approveAdminSubmission(id: string): Promise<any> {
    return this.request(`/api/admin/property-submissions/${id}/approve`, {
      method: 'POST',
    });
  }

  async rejectAdminSubmission(id: string, reason: string): Promise<any> {
    return this.request(`/api/admin/property-submissions/${id}/reject?reason=${encodeURIComponent(reason)}`, {
      method: 'POST',
    });
  }

  async convertAdminSubmission(id: string): Promise<{ detail: string; property_id: string; property_code: string }> {
    return this.request(`/api/admin/property-submissions/${id}/convert`, {
      method: 'POST',
    });
  }
}

export const apiClient = new ApiClient();
