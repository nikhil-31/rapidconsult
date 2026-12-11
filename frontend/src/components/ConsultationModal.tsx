import React, {useEffect, useState} from "react";
import {Button, Form, Input, Modal, Select, message} from "antd";
import debounce from "lodash.debounce";
import {
    createConsultation,
    updateConsultation,
    getDepartmentsByLocation,
    getUnitsByDepartment,
    searchUsers,
} from "../api/services";
import {Department} from "../models/Department";
import {Unit} from "../models/Unit";
import {UserModel} from "../models/UserModel";
import {Consultation} from "../models/Consultation";
import {useOrgLocation} from "../contexts/LocationContext";
import {parseApiError, toFormFieldErrors} from "../utils/apiErrors";

// Inputs of this form; API errors for these are shown next to the input.
const FORM_FIELDS = [
    "patient_name",
    "patient_age",
    "patient_sex",
    "department_id",
    "unit_id",
    "ward",
    "referred_to_doctor_id",
    "urgency",
    "diagnosis",
    "reason_for_referral",
];

const {Option} = Select;

interface ConsultationModalProps {
    visible: boolean;
    onClose: () => void;
    onCreated?: () => void;
    consultation?: Consultation | null;
    isEdit?: boolean;
}

const ConsultationModal: React.FC<ConsultationModalProps> = ({
                                                                 visible,
                                                                 onClose,
                                                                 onCreated,
                                                                 consultation,
                                                                 isEdit = false,
                                                             }) => {
    const {selectedLocation} = useOrgLocation();
    const [loading, setLoading] = useState(false);
    const [form] = Form.useForm();

    const [departments, setDepartments] = useState<Department[]>([]);
    const [units, setUnits] = useState<Unit[]>([]);
    const [unitLoading, setUnitLoading] = useState(false);
    const [doctorResults, setDoctorResults] = useState<UserModel[]>([]);
    const [doctorLoading, setDoctorLoading] = useState(false);

    // Prefill data if editing
    useEffect(() => {
        // The form only exists while the modal is open
        if (!visible) return;
        if (isEdit && consultation) {
            form.setFieldsValue({
                patient_name: consultation.patient_name,
                patient_age: consultation.patient_age,
                patient_sex: consultation.patient_sex,
                ward: consultation.ward,
                referred_to_doctor_id: consultation.referred_to_doctor?.id,
                urgency: consultation.urgency,
                diagnosis: consultation.diagnosis,
                reason_for_referral: consultation.reason_for_referral,
            });
        } else {
            form.resetFields();
        }
    }, [consultation, isEdit, visible, form]);

    // Fetch departments when modal opens (only for create mode)
    useEffect(() => {
        if (isEdit) return;
        const fetchDepartments = async () => {
            if (!selectedLocation?.location.id) return;
            try {
                const data = await getDepartmentsByLocation(selectedLocation.location.id);
                setDepartments(data);
            } catch (err) {
                console.error("Failed to fetch departments:", err);
            }
        };
        fetchDepartments();
    }, [selectedLocation, visible, isEdit]);

    const handleDepartmentChange = async (departmentId: number) => {
        form.setFieldsValue({unit_id: undefined});
        if (!departmentId) {
            setUnits([]);
            return;
        }
        try {
            setUnitLoading(true);
            const data = await getUnitsByDepartment(departmentId);
            setUnits(data);
        } catch (err) {
            console.error("Failed to fetch units:", err);
        } finally {
            setUnitLoading(false);
        }
    };

    const handleDoctorSearch = debounce(async (value: string) => {
        if (!value || value.trim().length < 2) {
            setDoctorResults([]);
            return;
        }
        const organization_id = selectedLocation?.organization.id ?? 0;
        const location_id = selectedLocation?.location.id ?? 0;
        try {
            setDoctorLoading(true);
            const users = await searchUsers(value, organization_id, location_id);
            setDoctorResults(users);
        } catch (err) {
            console.error("Doctor search failed:", err);
        } finally {
            setDoctorLoading(false);
        }
    }, 500);

    const handleSubmit = async () => {
        let values: any;
        try {
            values = await form.validateFields();
        } catch {
            // antd shows the validation messages next to the fields
            return;
        }

        const organizationId = selectedLocation?.organization?.id;
        const locationId = selectedLocation?.location?.id;
        if (!organizationId || !locationId) {
            message.error("Select a location before saving a consultation.");
            return;
        }

        // The API requires organization_id and location_id on every write, and
        // referred_to_doctor_id (a required input of this form) on create. The referring doctor is always the signed-in user, set by
        // the server, so it is not sent.
        const payload = {
            ...values,
            organization_id: organizationId,
            location_id: locationId,
        };

        try {
            setLoading(true);
            if (!isEdit) {
                payload.status = "pending";
                await createConsultation(payload);
            } else if (consultation?.id) {
                await updateConsultation(consultation.id, payload);
            }

            message.success(isEdit ? "Consultation updated." : "Consultation created.");
            form.resetFields();
            onClose();
            onCreated?.();
        } catch (err) {
            console.error("Error submitting consultation:", err);
            const parsed = parseApiError(err);
            if (parsed.status === 403) {
                message.error(parsed.general[0] || "You do not have access to this organization or location.");
                return;
            }
            const {fields, unmatched} = toFormFieldErrors(parsed.fieldErrors, FORM_FIELDS);
            if (fields.length > 0) {
                form.setFields(fields);
                form.scrollToField(fields[0].name);
            }
            const other = [...parsed.general, ...unmatched];
            if (other.length > 0) {
                message.error(other.join(" "));
            } else if (fields.length === 0) {
                message.error("Failed to save the consultation. Please try again.");
            }
        } finally {
            setLoading(false);
        }
    };

    return (
        <Modal
            open={visible}
            title={isEdit ? "Edit Consultation" : "Create Consultation"}
            onCancel={onClose}
            footer={[
                <Button key="cancel" onClick={onClose}>
                    Cancel
                </Button>,
                <Button
                    key="submit"
                    type="primary"
                    loading={loading}
                    onClick={handleSubmit}
                >
                    {isEdit ? "Update" : "Create"}
                </Button>,
            ]}
            width={800}
        >
            <Form
                form={form}
                layout="vertical"
                initialValues={{
                    urgency: "routine",
                    status: "pending",
                    patient_sex: "male",
                }}
            >
                <Form.Item
                    label="Patient Name"
                    name="patient_name"
                    rules={[{required: true, message: "Please enter patient name"}]}
                >
                    <Input/>
                </Form.Item>

                <Form.Item label="Patient Age" name="patient_age">
                    <Input type="number" min="0"/>
                </Form.Item>

                <Form.Item label="Patient Sex" name="patient_sex">
                    <Select>
                        <Option value="male">Male</Option>
                        <Option value="female">Female</Option>
                        <Option value="other">Other</Option>
                    </Select>
                </Form.Item>

                {/* Show only in create mode */}
                {!isEdit && (
                    <>
                        <Form.Item
                            label="Department"
                            name="department_id"
                            rules={[{required: true, message: "Please select a department"}]}
                        >
                            <Select
                                placeholder="Select department"
                                onChange={handleDepartmentChange}
                                loading={!departments.length}
                                disabled={!departments.length}
                            >
                                {departments.map((dept) => (
                                    <Option key={dept.id} value={dept.id}>
                                        {dept.name}
                                    </Option>
                                ))}
                            </Select>
                        </Form.Item>

                        <Form.Item
                            label="Unit"
                            name="unit_id"
                            rules={[{required: true, message: "Please select a unit"}]}
                        >
                            <Select
                                placeholder="Select unit"
                                loading={unitLoading}
                                disabled={!units.length}
                            >
                                {units.map((unit) => (
                                    <Option key={unit.id} value={unit.id}>
                                        {unit.name}
                                    </Option>
                                ))}
                            </Select>
                        </Form.Item>
                    </>
                )}

                <Form.Item label="Ward" name="ward">
                    <Input/>
                </Form.Item>

                <Form.Item
                    label="Referred To Doctor"
                    name="referred_to_doctor_id"
                    rules={[{required: true, message: "Please select a doctor"}]}
                >
                    <Select
                        showSearch
                        placeholder="Search doctor by name or username"
                        filterOption={false}
                        onSearch={handleDoctorSearch}
                        loading={doctorLoading}
                        notFoundContent={doctorLoading ? "Searching..." : "No doctors found"}
                    >
                        {doctorResults.map((user) => {
                            const orgId = user.organizations.find((org) =>
                                org.allowed_locations.some(
                                    (loc: any) => loc.id === selectedLocation?.location.id
                                )
                            )?.id;
                            // Not at this location: cannot be referred to from here
                            if (orgId === undefined) return null;
                            return (
                                <Option key={orgId} value={orgId}>
                                    {user.name || user.username}
                                </Option>
                            );
                        })}
                    </Select>
                </Form.Item>

                <Form.Item label="Urgency" name="urgency">
                    <Select>
                        <Option value="routine">Routine</Option>
                        <Option value="urgent">Urgent</Option>
                        <Option value="emergency">Emergency</Option>
                    </Select>
                </Form.Item>

                <Form.Item label="Diagnosis" name="diagnosis">
                    <Input/>
                </Form.Item>

                <Form.Item label="Reason for Referral" name="reason_for_referral">
                    <Input.TextArea rows={2}/>
                </Form.Item>
            </Form>
        </Modal>
    );
};

export default ConsultationModal;
