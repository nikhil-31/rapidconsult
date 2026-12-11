import React, {useEffect, useState} from 'react';
import {Modal, Form, Input, Select, Upload, Button, Typography, message} from 'antd';
import {UploadOutlined} from '@ant-design/icons';
import {Role} from '../models/Role';
import {UserModel} from '../models/UserModel';
import {OrgProfile} from '../models/OrgProfile';
import {createUser, fetchRoles, getLocations, updateAllowedLocations, updateUser} from "../api/services";
import {parseApiError, toFormFieldErrors} from "../utils/apiErrors";

const {Title} = Typography;

// Inputs of this form, and the API field names that map onto them.
const FORM_FIELDS = ['username', 'password', 'name', 'email', 'allowed_locations', 'role', 'job_title'];
const API_FIELD_TO_FORM_FIELD: Record<string, string> = {
    'org_profile.role': 'role',
    'org_profile.job_title': 'job_title',
};

interface CreateUserModalProps {
    selectedOrgId: string;
    orgs: OrgProfile[];
    onClose: () => void;
    onSuccess: () => void;
    editingUser?: UserModel | null;
}

export default function UserModal({
                                      selectedOrgId,
                                      orgs,
                                      onClose,
                                      onSuccess,
                                      editingUser = null,
                                  }: CreateUserModalProps) {

    const [roles, setRoles] = useState<Role[]>([]);
    const [locations, setLocations] = useState<any[]>([]);
    const [form] = Form.useForm();
    const [fileList, setFileList] = useState<any[]>([]);
    const isEditMode = Boolean(editingUser);
    const [saving, setSaving] = useState(false);
    const [createdUser, setCreatedUser] = useState<UserModel | null>(null);

    const loadRoles = async () => {
        try {
            const data = await fetchRoles();
            setRoles(data);
        } catch (error) {
            console.error('Failed to fetch roles:', error);
        }
    };

    const loadLocations = async () => {
        if (!selectedOrgId) return;
        try {
            const res = await getLocations(selectedOrgId);
            setLocations(res.results);
        } catch (error) {
            console.error('Failed to fetch locations:', error);
        }
    };

    useEffect(() => {
        loadRoles();
        loadLocations();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selectedOrgId]);

    useEffect(() => {
        if (editingUser) {
            const orgProfile = editingUser.organizations.find(
                (o) => o.organization.id.toString() === selectedOrgId
            );

            form.setFieldsValue({
                username: editingUser.username,
                name: editingUser.name,
                email: editingUser.email,
                password: '',
                role: orgProfile?.role?.id?.toString(),
                job_title: orgProfile?.job_title,
                allowed_locations: orgProfile?.allowed_locations?.map((loc) => loc.id) || [],
            });

            if (editingUser.profile_picture) {
                setFileList([
                    {
                        uid: '-1',
                        name: 'Existing Image',
                        status: 'done',
                        url: editingUser.profile_picture,
                    },
                ]);
            }
        }
        // Prefill only when a different user is opened for editing
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [editingUser]);

    // Shows API validation errors next to the matching inputs and everything
    // else (permission errors, errors for fields without an input) as a toast.
    const showSaveError = (error: unknown, fallback: string) => {
        const parsed = parseApiError(error);
        if (parsed.status === 403) {
            message.error(parsed.general[0] || 'Only organization admins can create or edit users.');
            return;
        }
        const {fields, unmatched} = toFormFieldErrors(parsed.fieldErrors, FORM_FIELDS, API_FIELD_TO_FORM_FIELD);
        if (fields.length > 0) {
            form.setFields(fields);
            form.scrollToField(fields[0].name);
        }
        const other = [...parsed.general, ...unmatched];
        if (other.length > 0) {
            message.error(other.join(' '));
        } else if (fields.length === 0) {
            message.error(fallback);
        }
    };

    const handleSubmit = async (values: any) => {
        // A user created by an earlier attempt whose location update failed:
        // retrying must update that user, not create a second one.
        const existingUser = editingUser ?? createdUser;

        const formData = new FormData();
        formData.append('username', values.username);
        if (values.password && existingUser === editingUser) {
            formData.append('password', values.password);
        }
        formData.append('name', values.name ?? '');
        formData.append('email', values.email);
        formData.append('org_profile.organization', selectedOrgId);
        formData.append('org_profile.role', values.role);
        formData.append('org_profile.job_title', values.job_title ?? '');

        const file = fileList[0]?.originFileObj;
        if (file) {
            formData.append('profile_picture', file);
        }

        setSaving(true);
        try {
            let savedUser: UserModel;
            try {
                if (existingUser) {
                    savedUser = await updateUser(existingUser.username, formData);
                } else {
                    savedUser = await createUser(formData);
                    setCreatedUser(savedUser);
                }
            } catch (error) {
                console.error('Failed to save user:', error);
                showSaveError(error, 'Failed to save the user. Please try again.');
                return;
            }

            const orgProfileId = (savedUser?.organizations ?? existingUser?.organizations ?? []).find(
                (o: OrgProfile) => String(o.organization?.id) === String(selectedOrgId)
            )?.id;

            // The user is saved at this point, so the list is refreshed either way.
            if (!orgProfileId) {
                onSuccess();
                message.warning('The user was saved, but their allowed locations could not be updated.');
                return;
            }

            try {
                await updateAllowedLocations(orgProfileId, values.allowed_locations);
            } catch (error) {
                console.error('Failed to update allowed locations:', error);
                onSuccess();
                showSaveError(error, 'The user was saved, but updating their allowed locations failed.');
                return;
            }

            message.success(isEditMode ? 'User updated.' : 'User created.');
            onSuccess();
            onClose();
        } finally {
            setSaving(false);
        }
    };

    return (
        <Modal
            open
            onCancel={onClose}
            title={isEditMode ? 'Edit User' : 'Create New User'}
            footer={null}
            width={600}
        >
            <Form
                layout="vertical"
                form={form}
                onFinish={handleSubmit}
                initialValues={{organization: selectedOrgId}}
            >
                <Title level={5}>User Details</Title>
                <Form.Item name="username" label="Username" rules={[{required: true}]}>
                    <Input disabled={isEditMode}/>
                </Form.Item>

                <Form.Item
                    name="password"
                    label={isEditMode ? 'Change Password (optional)' : 'Password'}
                    rules={!isEditMode ? [{required: true}] : []}
                >
                    <Input.Password disabled={isEditMode}/>
                </Form.Item>

                <Form.Item name="name" label="Full Name">
                    <Input/>
                </Form.Item>

                <Form.Item name="email" label="Email" rules={[{required: true, type: 'email'}]}>
                    <Input/>
                </Form.Item>

                <Form.Item label="Profile Picture">
                    <Upload
                        fileList={fileList}
                        onChange={({fileList: newFileList}) => {
                            if (newFileList.length > 1) {
                                newFileList = [newFileList[newFileList.length - 1]];
                            }
                            setFileList(newFileList);
                        }}
                        beforeUpload={() => false}
                        listType="picture"
                        maxCount={1}
                        accept="image/*"
                    >
                        <Button icon={<UploadOutlined/>}>Upload</Button>
                    </Upload>
                </Form.Item>

                <Form.Item
                    name="allowed_locations"
                    label="Allowed Locations"
                    rules={[{required: true, message: 'Please select at least one location'}]}
                >
                    <Select
                        mode="multiple"
                        placeholder="Select allowed locations"
                        showSearch
                        allowClear
                        optionFilterProp="label"
                        filterOption={(input, option) =>
                            (option?.label as string)?.toLowerCase().includes(input.toLowerCase())
                        }
                        options={locations.map(loc => ({
                            label: loc.name,
                            value: loc.id,
                        }))}
                    />
                </Form.Item>

                <Title level={5}>Organization Details</Title>

                <Form.Item label="Organization">
                    <Input
                        value={
                            orgs.find((org) => org.organization.id.toString() === selectedOrgId)
                                ?.organization.name || ''
                        }
                        disabled
                    />
                </Form.Item>

                <Form.Item name="role" label="Role" rules={[{required: true}]}>
                    <Select placeholder="Select Role">
                        {roles.map((role) => (
                            <Select.Option key={role.id} value={role.id}>
                                {role.name}
                            </Select.Option>
                        ))}
                    </Select>
                </Form.Item>

                <Form.Item name="job_title" label="Job Title">
                    <Input/>
                </Form.Item>

                <Form.Item>
                    <Button type="primary" htmlType="submit" block loading={saving} style={{marginTop: '1rem'}}>
                        {isEditMode ? 'Save Changes' : 'Create User'}
                    </Button>
                </Form.Item>
            </Form>
        </Modal>
    );
}
